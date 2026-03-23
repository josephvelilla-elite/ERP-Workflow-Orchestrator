import os
import re
import sys
import queue
import subprocess
import threading
import time
from datetime import datetime

import core.session as session
from config.s03_config import S03_MODULE_CONFIG
from core.db import fetch_all, execute_non_query
from core.ui import (
    print_step_header, print_success, print_error, print_warning,
    print_info, print_dim, print_separator,
    prompt, prompt_yes_no,
    add_notification, set_live_activity, clear_live_activity,
)

# ---------------------------------------------------------------------------
# Log directory
# ---------------------------------------------------------------------------
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_LOG_DIR      = os.path.join(_PROJECT_ROOT, 'logs', 'ValidationToSource')
os.makedirs(_LOG_DIR, exist_ok=True)

# ---------------------------------------------------------------------------
# Idle timeout (seconds of silence before sending \n to unblock pause)
# ---------------------------------------------------------------------------
_IDLE_SECONDS = 30


# ===========================================================================
# Live elapsed timer  (background thread — updates live_activity every second)
# ===========================================================================

class _ElapsedTimer:
    """Writes a live \r elapsed-time line to stdout every second.

    During bat execution (which produces concurrent [OUT]/[PROMPT] output)
    call pause_display() to stop \r writes so lines don't merge.
    resume_display() restores the live line for silent phases (SP, between
    sources).  Elapsed tracking and live_activity updates continue in both
    modes.
    """

    _LINE_W = 100   # safe overwrite width

    def __init__(self, label):
        self._label   = label          # e.g. "PPM/MOCK13PRE"
        self._start   = time.time()
        self._stop    = threading.Event()
        self._paused  = threading.Event()
        self._thread  = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def pause_display(self):
        """Stop \r writes during phases that produce interleaved output."""
        self._paused.set()
        sys.stdout.write(f'\r{" " * self._LINE_W}\r')
        sys.stdout.flush()

    def resume_display(self):
        """Resume \r writes after an interleaved-output phase ends."""
        self._paused.clear()

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=3)
        sys.stdout.write(f'\r{" " * self._LINE_W}\r')
        sys.stdout.flush()

    def _run(self):
        while not self._stop.wait(1.0):
            elapsed = int(time.time() - self._start)
            m, s    = elapsed // 60, elapsed % 60
            set_live_activity(f'S03 Validation | {self._label}  |  Elapsed: {m}:{s:02d}', level='info')
            if not self._paused.is_set():
                line = f'  [>>]  S03 Validation | {self._label}  |  Elapsed: {m}:{s:02d}'
                sys.stdout.write(f'\r{line:<{self._LINE_W}}')
                sys.stdout.flush()

    def elapsed_str(self):
        elapsed = int(time.time() - self._start)
        m, s    = elapsed // 60, elapsed % 60
        return f'{m}:{s:02d}'


# ===========================================================================
# Phase 1 — Query DB for validation script paths and data sources
# ===========================================================================

def _query_validation_rows():
    """Return list of dicts with 'sql_path' and 'data_source' (raw, {stage} not yet replaced)."""
    sql = (
        f"SELECT DISTINCT ValidationsToSource_SQLScriptPath, Data_Sources "
        f"FROM SETUP_CONVERSION_PLAN_{session.stage} cp "
        f"WHERE MODULE = '{session.module}' "
        f"AND Pillar <> 'Setup' "
        f"AND cp.LOAD_REQUIRED = 'Y' "
        f"AND Table_Name NOT LIKE '%POSTLOAD%' "
        f"AND ValidationsToSource_SQLScriptPath <> ''"
    )
    rows = fetch_all(session.conn, sql)
    return [
        {
            'sql_path':    (r['ValidationsToSource_SQLScriptPath'] or '').strip(),
            'data_source': (r['Data_Sources'] or '').strip(),
        }
        for r in rows
        if r['ValidationsToSource_SQLScriptPath'] and r['Data_Sources']
    ]


# ===========================================================================
# Phase 2 — Resolve {stage} in paths
# ===========================================================================

def _resolve_paths(rows):
    for r in rows:
        r['resolved_path'] = r['sql_path'].replace('{stage}', session.stage)
    return rows


# ===========================================================================
# Phase 3 — SQL file execution (GO-aware, same logic as S04)
# ===========================================================================

def _split_sql_batches(content):
    """Split SQL content on GO statements, ignoring GO inside block comments.

    Recognises GO with or without a trailing inline comment, e.g.:
        GO
        go -- end of batch
        GO  -- comment
    """
    _GO_RE   = re.compile(r'^\s*GO\b\s*(--.*)?$', re.IGNORECASE)
    batches  = []
    current  = []
    in_block = False

    for line in content.splitlines():
        i            = 0
        line_in_block = in_block
        while i < len(line):
            if in_block:
                if line[i:i+2] == '*/':
                    in_block = False
                    i += 2
                else:
                    i += 1
            else:
                if line[i:i+2] == '/*':
                    in_block = True
                    i += 2
                elif line[i:i+2] == '--':
                    break
                else:
                    i += 1

        if not line_in_block and _GO_RE.match(line):
            batch = '\n'.join(current).strip()
            if batch:
                batches.append(batch)
            current = []
        else:
            current.append(line)

    batch = '\n'.join(current).strip()
    if batch:
        batches.append(batch)
    return batches


def _execute_sql_file(resolved_path):
    """Execute a SQL file against session.conn, splitting on GO.

    Returns list of (batch_no, elapsed_seconds).
    Raises on first batch error — caller receives the exception.
    """
    with open(resolved_path, 'r', encoding='utf-8', errors='replace') as f:
        content = f.read()

    # Prepend GO so the first batch in this file always starts from a clean
    # batch boundary, regardless of any prior cursor state on the connection.
    content = 'GO\n' + content

    batches       = _split_sql_batches(content)
    cursor        = session.conn.cursor()
    batch_timings = []

    for batch_no, batch in enumerate(batches, 1):
        t0 = time.time()
        cursor.execute(batch)
        session.conn.commit()
        batch_timings.append((batch_no, time.time() - t0))

    return batch_timings


def _run_sql_with_retry(resolved_path, timer):
    """Execute a SQL file with retry/skip/abort on failure.

    The timer runs live during SQL execution so elapsed time is visible.
    It is paused only for the brief moment of printing the result, then
    resumed so it stays accurate across multiple files.

    Returns 'ok', 'skip', or 'abort'.
    Re-reads the file from disk on every attempt (user may have fixed it).
    """
    fname = os.path.basename(resolved_path)
    while True:
        try:
            timings = _execute_sql_file(resolved_path)
            total   = sum(t for _, t in timings)
            m, s    = int(total // 60), int(total % 60)
            timer.pause_display()
            print_success(f'{fname}  |  {len(timings)} batch(es)  |  {m}:{s:02d}')
            timer.resume_display()
            return 'ok'
        except Exception as exc:
            timer.pause_display()
            print_separator()
            print_error(f'SQL execution failed: {fname}')
            print_error(f'Error: {exc}')
            exc_str = str(exc)
            print_dim(f'Detail: {exc_str[:300]}')
            print_separator()
            choice = _error_prompt()
            timer.resume_display()
            if choice == 'R':
                print_info(f'Retrying: {fname} (re-reading from disk)...')
                continue
            elif choice == 'S':
                print_warning(f'Skipped: {fname}')
                return 'skip'
            else:
                return 'abort'


# ===========================================================================
# Phase 4 — Stored procedure execution
# ===========================================================================

def _run_sp_with_retry(data_source, sp_name, sp_program, timer):
    """Execute the validation SP with retry/skip/abort on failure.

    The SP call is fast so the timer is paused for the entire function —
    no live timer is needed, and all prints land on clean lines.

    Returns 'ok', 'skip', or 'abort'.
    """
    sp_call = (
        f"EXEC {sp_name} "
        f"@SOURCE = '{data_source}', "
        f"@MOCK = '{session.stage}', "
        f"@Validation_Program = '{sp_program}'"
    )
    timer.pause_display()
    while True:
        try:
            print_info(f'Executing SP for source: {data_source}')
            print_dim(f'  {sp_call}')
            cursor = session.conn.cursor()
            cursor.execute(sp_call)
            session.conn.commit()
            print_success(f'SP completed for source: {data_source}')
            timer.resume_display()
            return 'ok'
        except Exception as exc:
            print_separator()
            print_error(f'SP execution failed for source: {data_source}')
            print_error(f'Error: {exc}')
            print_dim(f'Detail: {str(exc)[:300]}')
            print_separator()
            choice = _error_prompt()
            if choice == 'R':
                print_info(f'Retrying SP for source: {data_source}...')
                continue
            elif choice == 'S':
                print_warning(f'Skipped SP for source: {data_source}')
                timer.resume_display()
                return 'skip'
            else:
                timer.resume_display()
                return 'abort'


# ===========================================================================
# Phase 5 — .bat execution (inline runner with S03-specific prompts)
# ===========================================================================

# Prompt substrings — matched case-insensitively against accumulated stdout.
# _P_SOURCE uses 'enter source' (no parenthetical) to match the S03 bat
# prompt "Enter Source for Tables (Ej DOE...):" which differs from the S02
# pattern "Enter Source (for tables):".
_P_PASSWORD    = 'do you require password protection'
_P_SOURCE      = 'enter source'
_P_MODULE      = 'enter module'
_P_OVERRIDE    = 'do you want override mock number'
_P_NEW_MOCK    = 'enter the new mock number'
_P_AGENCIES    = 'do you want to generate the reports by agencies'   # answer N

_KNOWN_PROMPTS = [_P_PASSWORD, _P_SOURCE, _P_MODULE, _P_OVERRIDE, _P_NEW_MOCK, _P_AGENCIES]


def _is_s03_prompt(text):
    p = text.lower()
    return any(kw in p for kw in _KNOWN_PROMPTS)


def _get_s03_response(prompt_text, data_source, module_answer):
    p = prompt_text.lower()

    if _P_PASSWORD in p:
        return 'N'

    if _P_SOURCE in p:
        return data_source

    if _P_MODULE in p:
        return module_answer

    if _P_OVERRIDE in p:
        # Answer yes if the stage shown in the .bat differs from session.stage.
        # The .bat shows db_current_mock; compare the same way as bat_runner.py.
        if session.stage == session.db_current_mock:
            return 'no'
        else:
            return 'yes'

    if _P_NEW_MOCK in p:
        return session.stage.replace('MOCK', '').replace('mock', '')

    if _P_AGENCIES in p:
        return 'N'

    return ''


def _reader(stdout, q):
    """Read subprocess stdout byte-by-byte; emit ('prompt', text) or ('line', text)."""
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
            if _is_s03_prompt(text):
                q.put(('prompt', text))
                buf = b''


def _run_bat_for_source(bat_path, data_source, module_answer):
    """Run the validation .bat for a single data_source.

    Returns (exit_code, log_lines).
    """
    if not os.path.isfile(bat_path):
        return -1, [f'File not found: {bat_path}']

    log = []
    q   = queue.Queue()

    env = os.environ.copy()
    env['PYTHONUNBUFFERED'] = '1'

    # Run from the bat's own directory so any relative paths inside the
    # Python script (e.g. 'Log Files\LogXXX.log') resolve correctly,
    # matching the behaviour when the bat is launched manually.
    bat_dir = os.path.dirname(os.path.abspath(bat_path))

    try:
        proc = subprocess.Popen(
            ['cmd', '/c', bat_path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
            env=env,
            cwd=bat_dir,
        )
    except Exception as exc:
        return -1, [str(exc)]

    reader_thread = threading.Thread(target=_reader, args=(proc.stdout, q), daemon=True)
    reader_thread.start()

    last_output = time.time()

    while True:
        try:
            kind, text = q.get(timeout=1.0)
            last_output = time.time()
        except queue.Empty:
            if proc.poll() is not None and q.empty():
                break
            if time.time() - last_output >= _IDLE_SECONDS:
                print_dim(f'[IDLE]   {_IDLE_SECONDS}s silence — sending newline to unblock')
                try:
                    proc.stdin.write(b'\n')
                    proc.stdin.flush()
                except OSError:
                    break
                last_output = time.time()
            continue

        if kind == '__EOF__':
            break

        log.append(text)

        if kind == 'prompt':
            print_dim(f'[PROMPT] {text}')
            response = _get_s03_response(text, data_source, module_answer)
            print_dim(f'[SEND]   {response}')
            try:
                proc.stdin.write((response + '\n').encode())
                proc.stdin.flush()
                last_output = time.time()
            except OSError:
                break
        else:
            print_dim(f'[OUT]    {text}')

    proc.wait()
    return proc.returncode, log


_BAT_ERROR_PATTERNS = ('Traceback (most recent call last)', 'Error:', 'Exception:')


def _bat_error_lines(log):
    """Return lines from log that match known Python error/exception patterns."""
    return [l for l in log if any(p in l for p in _BAT_ERROR_PATTERNS)]


def _run_bat_with_retry(bat_path, data_source, module_answer, timer):
    """Run the validation .bat with retry/skip/abort on failure.

    Failure is declared when:
      - exit_code != 0, OR
      - exit_code == 0 but the captured output contains Python error patterns
        (e.g. Traceback, UnicodeEncodeError) indicating a non-fatal crash
        that the bat process swallowed.

    timer.pause_display() is called before the bat runs (so the \r timer
    line does not merge with [OUT]/[PROMPT] output) and resumed after.

    Returns 'ok', 'skip', or 'abort'.
    """
    while True:
        timer.pause_display()
        print_info(f'Running validation report .bat for source: {data_source}')
        exit_code, log = _run_bat_for_source(bat_path, data_source, module_answer)
        timer.resume_display()

        errors_in_log = _bat_error_lines(log)

        if exit_code == 0 and not errors_in_log:
            print_success(f'.bat completed for source: {data_source}')
            return 'ok'

        # Failure path — either bad exit code or error patterns in output
        print_separator()
        if exit_code != 0:
            print_error(f'.bat failed for source: {data_source}  |  Exit code: {exit_code}')
        else:
            print_warning(
                f'.bat exited with code 0 but errors were detected in output '
                f'for source: {data_source}'
            )

        if errors_in_log:
            print_dim('Error lines detected in output:')
            for line in errors_in_log[:10]:
                print_dim(f'  {line}')
        elif log:
            print_dim('Last output lines:')
            for line in log[-10:]:
                print_dim(f'  {line}')

        print_separator()

        choice = _error_prompt()
        if choice == 'R':
            print_info(f'Retrying .bat for source: {data_source}...')
            continue
        elif choice == 'S':
            print_warning(f'Skipped .bat for source: {data_source}')
            return 'skip'
        else:
            return 'abort'


# ===========================================================================
# Error prompt helper
# ===========================================================================

def _error_prompt():
    """Prompt user for retry / skip / abort. Returns 'R', 'S', or 'A'."""
    while True:
        raw = prompt('[R] Retry  |  [S] Skip and continue  |  [A] Abort S03', default='R')
        val = raw.strip().upper()
        if val in ('R', 'S', 'A'):
            return val
        print_warning('Enter R, S, or A.')


# ===========================================================================
# Log writer
# ===========================================================================

def _write_log(results, overall_start, overall_end):
    ts       = datetime.now().strftime('%Y%m%d_%H%M%S')
    filepath = os.path.join(
        _LOG_DIR,
        f's03_{session.module}_{session.stage}_{ts}.log',
    )

    def fmt(sec):
        m, s = int(sec // 60), int(sec % 60)
        return f'{m}:{s:02d}'

    lines = [
        'ERP Conversion Orchestrator -- S03 Validation To Source Log',
        '=' * 70,
        f'Stage   : {session.stage}',
        f'Module  : {session.module}',
        f'Date    : {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}',
        '=' * 70, '',
    ]

    for r in results:
        lines.append(f'[{r["type"]}]  {r["subject"]}  ->  {r["status"]}')

    ok      = sum(1 for r in results if r['status'] == 'OK')
    skipped = sum(1 for r in results if r['status'] == 'SKIPPED')
    failed  = sum(1 for r in results if r['status'] == 'ABORTED')

    lines += [
        '',
        '=' * 70,
        f'Total time : {fmt(overall_end - overall_start)}',
        f'OK         : {ok}',
        f'SKIPPED    : {skipped}',
        f'ABORTED    : {failed}',
        '=' * 70,
    ]

    try:
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines))
        print_info(f'S03 log -> {filepath}')
    except Exception as exc:
        print_warning(f'Could not write S03 log: {exc}')


# ===========================================================================
# Main entry point
# ===========================================================================

def run():
    print_step_header('S03', 'VALIDATION TO SOURCE')
    print_info(f'Stage  : {session.stage}')
    print_info(f'Module : {session.module}')
    print_separator()

    # -- Module config check -----------------------------------------------
    cfg = S03_MODULE_CONFIG.get(session.module)
    if not cfg:
        print_error(f'No S03 config defined for module {session.module} in config/s03_config.py.')
        return

    bat_path      = cfg['bat_path']
    module_answer = cfg['module_answer']
    sp_name       = cfg['sp_name']
    sp_program    = cfg['sp_program']

    # -- Phase 1: Query ----------------------------------------------------
    print_info('Querying validation script paths and data sources...')
    try:
        rows = _query_validation_rows()
    except Exception as exc:
        print_error(f'Query failed: {exc}')
        return

    if not rows:
        print_warning(f'No validation scripts found for {session.module} / {session.stage}.')
        return

    # -- Phase 2: Resolve {stage} ------------------------------------------
    rows = _resolve_paths(rows)

    # Distinct SQL paths (ordered, deduplicated — preserves first-seen order)
    seen_paths  = {}
    for r in rows:
        if r['resolved_path'] not in seen_paths:
            seen_paths[r['resolved_path']] = r

    distinct_paths   = list(seen_paths.values())
    distinct_sources = list(dict.fromkeys(r['data_source'] for r in rows))

    print_info(f'Found {len(distinct_paths)} distinct SQL script(s) and {len(distinct_sources)} data source(s).')

    # Check file existence upfront
    missing = [r for r in distinct_paths if not os.path.isfile(r['resolved_path'])]
    if missing:
        print_warning(f'{len(missing)} SQL file(s) not found:')
        for r in missing:
            print_info(f'  {r["resolved_path"]}')
        if not prompt_yes_no('Continue anyway (missing files will be skipped)?', default='no'):
            return

    print_separator()

    # -- Start live timer --------------------------------------------------
    timer = _ElapsedTimer(f'{session.module}/{session.stage}')
    timer.start()

    overall_start = time.time()
    results       = []
    aborted       = False

    try:
        # -- Phase 3: Execute distinct SQL files ---------------------------
        print_info('PHASE 3 — SQL Script Execution')
        print_separator()

        for r in distinct_paths:
            path  = r['resolved_path']
            fname = os.path.basename(path)

            if not os.path.isfile(path):
                timer.pause_display()
                print_warning(f'Skipping (file not found): {fname}')
                timer.resume_display()
                results.append({'type': 'SQL', 'subject': fname, 'status': 'SKIPPED'})
                continue

            timer.pause_display()
            print_info(f'Executing: {fname}')
            timer.resume_display()
            outcome = _run_sql_with_retry(path, timer)
            results.append({'type': 'SQL', 'subject': fname, 'status': outcome.upper()})

            if outcome == 'abort':
                aborted = True
                break

            timer.pause_display()
            print_separator()
            timer.resume_display()

        if not aborted:
            # -- Phase 4: Loop per Data_Source -----------------------------
            timer.pause_display()
            print_info('PHASE 4 — Stored Procedure + Validation Report per Data Source')
            print_separator()
            timer.resume_display()

            for data_source in distinct_sources:
                timer.pause_display()
                print_info(f'--- Data Source: {data_source} ---')
                timer.resume_display()

                # SP
                outcome = _run_sp_with_retry(data_source, sp_name, sp_program, timer)
                results.append({'type': 'SP', 'subject': f'{sp_name} [{data_source}]', 'status': outcome.upper()})

                if outcome == 'abort':
                    aborted = True
                    break

                print_separator()

                # .bat
                outcome = _run_bat_with_retry(bat_path, data_source, module_answer, timer)
                results.append({'type': 'BAT', 'subject': f'Validation Report [{data_source}]', 'status': outcome.upper()})

                if outcome == 'abort':
                    aborted = True
                    break

                timer.pause_display()
                print_separator()
                timer.resume_display()

    finally:
        # Always stop the timer and clean up live activity
        timer.stop()
        clear_live_activity()

    overall_end = time.time()
    elapsed_str = timer.elapsed_str()

    # -- Summary -----------------------------------------------------------
    ok      = sum(1 for r in results if r['status'] == 'OK')
    skipped = sum(1 for r in results if r['status'] == 'SKIPPED')
    failed  = sum(1 for r in results if r['status'] in ('ABORT', 'ABORTED'))

    print_separator()
    print_info(f'S03 complete  |  OK: {ok}  SKIPPED: {skipped}  ABORTED: {failed}  |  Time: {elapsed_str}')

    _write_log(results, overall_start, overall_end)

    notif_level = 'ok' if (failed == 0 and not aborted) else 'warn'
    notif_msg   = (
        f'S03 Validation {session.module}/{session.stage}  |  '
        f'OK:{ok}  SKIPPED:{skipped}  ABORTED:{failed}  |  Time: {elapsed_str}'
    )
    add_notification(notif_msg, level=notif_level)
