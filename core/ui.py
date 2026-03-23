import os
import sys
import time
import threading
from colorama import Fore, Style, init
import core.session as session

init(autoreset=True)

# ---------------------------------------------------------------------------
# Layout constants
# ---------------------------------------------------------------------------
BOX_W    = 74    # Header / step box width
LINE_W   = 120   # Safe overwrite width for LiveBoard lines

# ---------------------------------------------------------------------------
# Color aliases
# ---------------------------------------------------------------------------
CH  = Fore.CYAN    + Style.BRIGHT   # Header / box
CS  = Fore.GREEN   + Style.BRIGHT   # Success
CE  = Fore.RED     + Style.BRIGHT   # Error
CW  = Fore.YELLOW  + Style.BRIGHT   # Warning
CI  = Fore.WHITE   + Style.NORMAL   # Info
CD  = Fore.WHITE   + Style.DIM      # Dim / subprocess output
CA  = Fore.MAGENTA + Style.BRIGHT   # Accent / step header
CR  = Style.RESET_ALL

# ---------------------------------------------------------------------------
# Thread-safe print lock
# Status message functions use _tprint(); structural elements use print().
# ---------------------------------------------------------------------------
_print_lock = threading.Lock()

def _tprint(*args, **kwargs):
    with _print_lock:
        print(*args, **kwargs)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def clear():
    os.system('cls')

def _inner(width=BOX_W):
    return width - 2

def _pad(text, width):
    return text[:width].ljust(width)


# ---------------------------------------------------------------------------
# Notification center
# ---------------------------------------------------------------------------
_NOTIF_COLORS = {'ok': CS, 'warn': CW, 'info': CI}
_NOTIF_LABELS = {'ok': '[OK]  ', 'warn': '[~~]  ', 'info': '[i]   '}

def add_notification(msg, level='ok'):
    """Append a persistent notification shown in the header after every clear."""
    session.notifications.append({'level': level, 'msg': msg})

def set_live_activity(msg, level='info'):
    """Set the live activity slot (replaces any previous value)."""
    session.live_activity = {'level': level, 'msg': msg}

def clear_live_activity():
    """Remove the live activity slot."""
    session.live_activity = None

def _render_live_activity():
    if not session.live_activity:
        return
    n     = session.live_activity
    color = _NOTIF_COLORS.get(n['level'], CI)
    line  = f'  [>>]  {n["msg"]}'
    print(CH + '  LIVE ACTIVITY' + CR)
    print(CD + '  +' + '-' * (BOX_W - 4) + '+' + CR)
    print(color + _pad(line, BOX_W - 2) + CR)
    print(CD + '  +' + '-' * (BOX_W - 4) + '+' + CR)
    print()

def _render_notifications():
    if not session.notifications:
        return
    print(CH + '  NOTIFICATIONS' + CR)
    print(CD + '  +' + '-' * (BOX_W - 4) + '+' + CR)
    for n in session.notifications:
        color = _NOTIF_COLORS.get(n['level'], CI)
        label = _NOTIF_LABELS.get(n['level'], '      ')
        line  = f'  {label}{n["msg"]}'
        print(color + _pad(line, BOX_W - 2) + CR)
    print(CD + '  +' + '-' * (BOX_W - 4) + '+' + CR)
    print()


# ---------------------------------------------------------------------------
# Structural elements  (main thread only)
# ---------------------------------------------------------------------------
def print_banner():
    inner    = _inner()
    title    = 'ERP CONVERSION ORCHESTRATOR'
    subtitle = 'Hacienda ERP  |  Workflow Automation'
    version  = 'v1.0'
    print()
    print(CH + '+' + '-' * inner + '+')
    print(CH + '|' + ' ' * inner + '|')
    print(CH + '|' + title.center(inner)    + '|')
    print(CH + '|' + subtitle.center(inner) + '|')
    print(CH + '|' + version.center(inner)  + '|')
    print(CH + '|' + ' ' * inner + '|')
    print(CH + '+' + '-' * inner + '+' + CR)
    print()


def print_header():
    inner      = _inner()
    stage_str  = session.stage  or '--'
    module_str = session.module or '--'
    pre_note   = f'  [PRE -- import uses {session.prev_mock}]' if session.is_pre_mock else ''

    print(CH + '+' + '-' * inner + '+')
    print(CH + '|' + _pad(f'  Stage  : {stage_str}{pre_note}', inner) + '|')
    print(CH + '|' + _pad(f'  Module : {module_str}',          inner) + '|')
    print(CH + '|' + _pad('  [M] Change Mock',                 inner) + '|')
    print(CH + '+' + '-' * inner + '+' + CR)

    _render_live_activity()
    _render_notifications()


def print_step_header(step_id, step_name):
    inner = _inner()
    label = f'  [ {step_id} ]  {step_name}'
    print()
    print(CA + '+' + '=' * inner + '+')
    print(CA + '|' + _pad(label, inner) + '|')
    print(CA + '+' + '=' * inner + '+' + CR)


def print_separator():
    _tprint(CD + '  ' + '-' * (BOX_W - 4) + CR)


# ---------------------------------------------------------------------------
# Status messages  (thread-safe)
# ---------------------------------------------------------------------------
def print_success(msg):  _tprint(CS + '  [OK] ' + CR + msg)
def print_error(msg):    _tprint(CE + '  [!!] ' + CR + msg)
def print_warning(msg):  _tprint(CW + '  [~~] ' + CR + msg)
def print_info(msg):     _tprint(CI + '  [  ] ' + msg + CR)
def print_dim(msg):      _tprint(CD + '        ' + msg + CR)


# ---------------------------------------------------------------------------
# Prompts  (main thread only)
# ---------------------------------------------------------------------------
def prompt(msg, default=None):
    suffix = f' [{default}]' if default is not None else ''
    try:
        val = input(CI + f'\n  >>  {msg}{suffix}: ' + CR).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return default or ''
    return val if val else (default or '')


def prompt_yes_no(msg, default='yes'):
    opts = 'Y/n' if default == 'yes' else 'y/N'
    try:
        val = input(CI + f'\n  >>  {msg} ({opts}): ' + CR).strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return default == 'yes'
    if not val:
        return default == 'yes'
    return val in ('y', 'yes')


def select_from_list(title, items):
    print()
    print(CH + f'  {title}' + CR)
    print_separator()
    for i, item in enumerate(items, 1):
        print(CI + f'    {i:>3}.  {item}' + CR)
    print_separator()
    while True:
        raw = prompt(f'Enter number (1-{len(items)})')
        try:
            idx = int(raw)
            if 1 <= idx <= len(items):
                return items[idx - 1]
        except (ValueError, TypeError):
            pass
        print_warning(f'Please enter a number between 1 and {len(items)}.')


def select_multiple_from_list(title, items, hint='Enter numbers separated by commas, or ENTER to skip all'):
    if not items:
        return []
    print()
    print(CW + f'  {title}' + CR)
    print_separator()
    for i, item in enumerate(items, 1):
        print(CW + f'    {i:>3}.  {item}' + CR)
    print_separator()
    raw = prompt(hint, default='')
    if not raw:
        return []
    selected = []
    for part in raw.split(','):
        try:
            idx = int(part.strip())
            if 1 <= idx <= len(items):
                selected.append(items[idx - 1])
        except (ValueError, TypeError):
            pass
    return selected


# ---------------------------------------------------------------------------
# Table renderer  (main thread only)
# ---------------------------------------------------------------------------
def _status_color(s):
    s = s.upper()
    if 'SUCCESS' in s: return CS
    if 'FAILED'  in s: return CE
    if 'SKIP'    in s: return CW
    return CI

def print_table(headers, rows, status_col=None):
    if not rows:
        print_info('No data to display.')
        return
    str_rows   = [[str(v) if v is not None else '--' for v in row] for row in rows]
    col_widths = [len(h) for h in headers]
    for row in str_rows:
        for i, cell in enumerate(row):
            if i < len(col_widths):
                col_widths[i] = max(col_widths[i], len(cell))

    def _seg(w): return '-' * (w + 2)
    def _row_str(cells, color=None):
        parts = []
        for i, (cell, w) in enumerate(zip(cells, col_widths)):
            padded = cell.ljust(w)
            c = color if (color and status_col is not None and i == status_col) else CI
            parts.append(c + padded + CR)
        return '  | ' + ' | '.join(parts) + ' |'

    border = '  +' + '+'.join(_seg(w) for w in col_widths) + '+'
    print()
    print(CD + border + CR)
    print(_row_str(headers))
    print(CD + border + CR)
    for row in str_rows:
        color = _status_color(row[status_col]) if (status_col is not None and status_col < len(row)) else None
        print(_row_str(row, color))
    print(CD + border + CR)
    print()


# ---------------------------------------------------------------------------
# Live Status Board  (parallel load display)
# ---------------------------------------------------------------------------
_BOARD_STATUS = {
    'QUEUED':  ('QUEUED  ', CD),
    'ACTIVE':  ('ACTIVE  ', CW),
    'SUCCESS': ('SUCCESS ', CS),
    'FAILED':  ('FAILED  ', CE),
    'SKIPPED': ('SKIPPED ', CW),
}

class LiveBoard:
    """
    Redraws a status table in-place every second using ANSI cursor movement.
    Workers call board.update(table, status, duration) to update their row.
    All prints from workers must be suppressed while the board is active.
    """

    def __init__(self, tables, workers):
        self._tables  = tables
        self._workers = workers
        self._states  = {t: {'status': 'QUEUED', 'duration': ''} for t in tables}
        self._lock    = threading.Lock()
        self._start   = time.time()
        self._lines   = 0
        self._running = False
        self._thread  = None

    def update(self, table, status, duration=''):
        with self._lock:
            if table in self._states:
                self._states[table] = {'status': status, 'duration': duration}

    def start(self):
        self._draw()
        self._running = True
        self._thread  = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=3)
        self._draw()   # Final render

    def _loop(self):
        while self._running:
            time.sleep(1)
            self._draw()

    def _draw(self):
        with self._lock:
            lines = self._build()
        out = []
        if self._lines > 0:
            out.append(f'\033[{self._lines}A\r')
        for line in lines:
            # Pad to LINE_W to overwrite any previous longer content
            padded = (line + ' ' * LINE_W)[:LINE_W]
            out.append(f'\r{padded}\n')
        sys.stdout.write(''.join(out))
        sys.stdout.flush()
        self._lines = len(lines)

    def _build(self):
        elapsed = int(time.time() - self._start)
        el_str  = f'{elapsed // 60}:{elapsed % 60:02d}'
        done    = sum(1 for s in self._states.values()
                      if s['status'] in ('SUCCESS', 'FAILED', 'SKIPPED'))

        name_w = max((len(t) for t in self._tables), default=20)
        name_w = max(name_w, 20)
        sep    = f'  +{"-" * (name_w + 2)}+{"-" * 10}+{"-" * 10}+'

        lines = [
            f'  Parallel Load  |  {self._workers} worker(s)  |  Elapsed: {el_str}',
            sep,
            f'  | {"Table":<{name_w}} | {"Status":<8} | {"Duration":<8} |',
            sep,
        ]

        for t in self._tables:
            s      = self._states.get(t, {'status': 'QUEUED', 'duration': ''})
            label, color = _BOARD_STATUS.get(s['status'], ('?       ', CI))
            dur    = (s['duration'] or '')[:8].ljust(8)
            # Color the label (already 8 chars), pad table name plainly
            colored = color + label + CR
            lines.append(f'  | {t:<{name_w}} | {colored} | {dur} |')

        lines += [
            sep,
            f'  Completed: {done} / {len(self._tables)}',
        ]
        return lines
