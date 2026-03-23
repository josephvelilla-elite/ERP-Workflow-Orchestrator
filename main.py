import sys
import os

# ---------------------------------------------------------------------------
# Bootstrap: settings must be imported first to add HCM path to sys.path
# ---------------------------------------------------------------------------
import config.settings  # noqa: F401  (side-effect: appends HCM_FUNCTIONS_PATH)

try:
    from HCM_functions import AskMock
except ImportError:
    print()
    print('  [!!] ERROR: Cannot import HCM_functions.')
    print(f'       Expected path: {config.settings.HCM_FUNCTIONS_PATH}')
    print('       Verify the path in config/settings.py and try again.')
    sys.exit(1)

import core.session as session
from core.db import get_connection, fetch_all
from core.ui import (
    clear, print_banner, print_header, print_step_header,
    print_success, print_error, print_warning, print_info,
    print_separator, select_from_list, prompt,
)
from utils.mock_helper import initialize_mock_session


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _set_output_encoding():
    """Allow Unicode box-drawing characters on Windows terminals."""
    try:
        if hasattr(sys.stdout, 'reconfigure'):
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass


def _select_module():
    """Query available modules from the conversion plan and prompt user."""
    try:
        rows = fetch_all(
            session.conn,
            f"SELECT DISTINCT Module "
            f"FROM SETUP_CONVERSION_PLAN_{session.stage} "
            f"WHERE Module <> 'Setup' "
            f"ORDER BY Module"
        )
    except Exception as exc:
        print_error(f'Could not query modules: {exc}')
        return None

    modules = [r['Module'].strip() for r in rows if r['Module']]
    if not modules:
        print_warning(f'No modules found in SETUP_CONVERSION_PLAN_{session.stage}.')
        return None

    return select_from_list('Select Module', modules)


def _do_change_mock():
    """Re-run AskMock(), reinitialise session mock vars, and force module re-selection."""
    print_info('Changing mock...')
    new_stage = AskMock()
    initialize_mock_session(new_stage)
    session.module = None   # force re-selection


def _ensure_module():
    """Select a module if one is not already set."""
    if not session.module:
        session.module = _select_module()


# ---------------------------------------------------------------------------
# Menu options
# ---------------------------------------------------------------------------

_MENU = [
    ('1', 'S02  Load Staging Files'),
    ('2', 'S03  Validation To Source'),
    ('3', 'S04  Conversion Workflow'),
    ('M', 'Change Mock'),
    ('X', 'Exit'),
]


def _print_menu():
    print_separator()
    print_info('  WORKFLOW MENU')
    print_separator()
    for key, label in _MENU:
        print_info(f'  [{key}]  {label}')
    print_separator()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    _set_output_encoding()
    clear()
    print_banner()

    # -- Open DB connection ------------------------------------------------
    try:
        session.conn = get_connection()
    except Exception as exc:
        print_error(f'Database connection failed: {exc}')
        sys.exit(1)

    # -- Initial mock selection -------------------------------------------
    raw_stage = AskMock()
    initialize_mock_session(raw_stage)

    # -- Initial module selection -----------------------------------------
    clear()
    print_header()
    session.module = _select_module()
    if not session.module:
        print_error('No module selected. Exiting.')
        session.conn.close()
        sys.exit(1)

    # -- Main loop --------------------------------------------------------
    while True:
        clear()
        print_header()
        _print_menu()

        choice = prompt('Select option').strip().upper()

        if choice == '1':
            if not session.module:
                _ensure_module()
            if session.module:
                from steps.s02_load_staging import run as run_s02
                run_s02()
                input('\n  Press ENTER to return to menu...')

        elif choice == '2':
            if not session.module:
                _ensure_module()
            if session.module:
                from steps.s03_validation_to_source import run as run_s03
                run_s03()
                input('\n  Press ENTER to return to menu...')

        elif choice == '3':
            if not session.module:
                _ensure_module()
            if session.module:
                from steps.s04_conversion import run as run_s04
                run_s04()
                input('\n  Press ENTER to return to menu...')

        elif choice == 'M':
            _do_change_mock()
            clear()
            print_header()
            _ensure_module()

        elif choice == 'X':
            print_info('Closing connection...')
            try:
                session.conn.close()
            except Exception:
                pass
            print_info('Goodbye.')
            break

        else:
            print_warning(f'Unknown option: [{choice}]')
            input('\n  Press ENTER to continue...')


if __name__ == '__main__':
    main()
