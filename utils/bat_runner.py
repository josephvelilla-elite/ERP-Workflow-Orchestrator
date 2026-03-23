import os
import subprocess
import threading
import queue
import time

import core.session as session
from core.ui import print_dim, print_warning

# ---------------------------------------------------------------------------
# Log directory — import programs write their .log files relative to CWD.
# We set the subprocess CWD to this folder so logs land here, not the root.
# ---------------------------------------------------------------------------
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_LOGS_DIR     = os.path.join(_PROJECT_ROOT, 'logs')
os.makedirs(_LOGS_DIR, exist_ok=True)


# ---------------------------------------------------------------------------
# Exact substrings used to identify each interactive prompt.
# Matched case-insensitively against the accumulated stdout buffer.
# Only these patterns will trigger an active stdin response.
# ---------------------------------------------------------------------------
_PROMPT_OVERRIDE_MOCK = 'do you want override mock number'  # -> yes / no
_PROMPT_NEW_MOCK      = 'enter the new mock number'          # -> stripped mock number
_PROMPT_SOURCE        = 'enter source (for tables)'          # -> Data_Sources value
_PROMPT_FILENAME      = 'enter the csv file name'            # -> resolved filename

# Seconds of output silence before we send \n to unblock a pause/unknown wait.
# During a long INSERT the process is silent too, but sending \n is harmless —
# it queues in stdin and gets consumed when the program reaches its next read.
_IDLE_SECONDS = 30


# ---------------------------------------------------------------------------
# Background stdout reader
# ---------------------------------------------------------------------------
def _reader(stdout, q):
    """
    Read subprocess stdout one byte at a time.

    Emit ('prompt', text) when the buffer ends with ': ' AND the text matches
    a known prompt pattern — only then is it a real interactive prompt.

    Emit ('line', text) for every newline-terminated output line.

    Unrecognised ': ' endings (informational prints) are held in the buffer
    and flushed as a regular line when the next newline arrives.
    """
    buf = b''
    while True:
        ch = stdout.read(1)
        if not ch:
            if buf.strip():
                q.put(('line', buf.decode('utf-8', errors='replace').strip()))
            q.put(('__EOF__', ''))
            break

        buf += ch

        if ch == b'\n':
            text = buf.decode('utf-8', errors='replace').strip()
            if text:
                q.put(('line', text))
            buf = b''
        elif buf.endswith(b': '):
            text = buf.decode('utf-8', errors='replace').strip()
            # Only promote to 'prompt' if it matches a known interactive pattern.
            # Informational prints (e.g. "CSV file encoding: ") stay as output.
            if _is_known_prompt(text):
                q.put(('prompt', text))
                buf = b''
            # else: leave buf as-is; the value that follows will complete the line


def _is_known_prompt(text):
    """Return True only if text matches one of our known interactive prompts."""
    p = text.lower()
    return (
        _PROMPT_OVERRIDE_MOCK in p or
        _PROMPT_NEW_MOCK      in p or
        _PROMPT_SOURCE        in p or
        _PROMPT_FILENAME      in p
    )


# ---------------------------------------------------------------------------
# Response logic
# ---------------------------------------------------------------------------
def _get_response(prompt_text, resolved_filename, data_sources):
    """
    Map a known prompt to the correct stdin response.
    Always returns a string (never None) because we only call this
    for prompts that passed _is_known_prompt().
    """
    p = prompt_text.lower()

    if _PROMPT_OVERRIDE_MOCK in p:
        if session.stage == session.db_current_mock:
            return 'no'
        else:
            return 'yes'

    if _PROMPT_NEW_MOCK in p:
        # AskMock() prepends 'MOCK', so we only send the suffix.
        # e.g. "MOCK13PRE" -> "13PRE",  "MOCK12" -> "12"
        return session.stage.replace('MOCK', '').replace('mock', '')

    if _PROMPT_SOURCE in p:
        return data_sources

    if _PROMPT_FILENAME in p:
        return resolved_filename

    # Fallback — should never reach here given _is_known_prompt guard
    return ''


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def run_bat(bat_path, resolved_filename, data_sources, verbose=True):
    """
    Execute a .bat file interactively, auto-responding to known prompts.

    No hard kill timeout — the process runs until it exits naturally.
    An idle monitor sends \\n after _IDLE_SECONDS of silence to unblock
    pause commands or any end-of-script waits.

    Parameters
    ----------
    bat_path          : str   Full path to the .bat file ({stage} already resolved)
    resolved_filename : str   CSV filename with extension
    data_sources      : str   Source value (e.g. "PRIFAS")

    Returns
    -------
    (exit_code : int, log : list[str])
        exit_code  0   = success
                   > 0 = process reported failure
                   -1  = failed to launch
        log        captured stdout lines
    """
    if not os.path.isfile(bat_path):
        print_warning(f'bat_runner: file not found -> {bat_path}')
        return -1, [f'File not found: {bat_path}']

    log = []
    q   = queue.Queue()

    # Run child Python unbuffered so prompts reach us immediately
    env = os.environ.copy()
    env['PYTHONUNBUFFERED'] = '1'

    try:
        proc = subprocess.Popen(
            ['cmd', '/c', bat_path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
            env=env,
            cwd=_LOGS_DIR,   # log files written by import programs land here
        )
    except Exception as exc:
        print_warning(f'bat_runner: failed to launch -> {exc}')
        return -1, [str(exc)]

    reader_thread = threading.Thread(target=_reader, args=(proc.stdout, q), daemon=True)
    reader_thread.start()

    last_output_time = time.time()

    while True:
        try:
            kind, text = q.get(timeout=1.0)
            last_output_time = time.time()   # reset idle clock on any output
        except queue.Empty:
            # Process exited and queue is drained — we are done
            if proc.poll() is not None and q.empty():
                break

            # Idle monitor: silence for _IDLE_SECONDS -> send \n to unblock
            # pause commands or any unknown end-of-script wait.
            # During a long INSERT this \n is harmless — it queues in stdin
            # and is consumed when the program next calls input() or pause.
            if time.time() - last_output_time >= _IDLE_SECONDS:
                if verbose:
                    print_dim(f'[IDLE]   {_IDLE_SECONDS}s silence — sending newline to unblock')
                try:
                    proc.stdin.write(b'\n')
                    proc.stdin.flush()
                except OSError:
                    break
                last_output_time = time.time()   # reset so we don't spam

            continue

        if kind == '__EOF__':
            break

        log.append(text)

        if kind == 'prompt':
            if verbose:
                print_dim(f'[PROMPT] {text}')
            response = _get_response(text, resolved_filename, data_sources)
            if verbose:
                print_dim(f'[SEND]   {response}')
            try:
                proc.stdin.write((response + '\n').encode())
                proc.stdin.flush()
                last_output_time = time.time()   # sending counts as activity
            except OSError:
                break

        else:  # kind == 'line'
            if verbose:
                print_dim(f'[OUT]    {text}')

    proc.wait()
    return proc.returncode, log
