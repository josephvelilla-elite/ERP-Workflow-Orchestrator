import os
import re
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

import core.session as session
from config.settings import PARALLEL_LOAD_WORKERS
from core.db import fetch_all, fetch_scalar, execute_non_query, get_connection
from core.ui import (
    print_step_header, print_success, print_error, print_warning,
    print_info, print_separator, print_table,
    select_multiple_from_list, prompt,
    LiveBoard, add_notification,
)
from utils.file_finder import find_latest_file
from utils.bat_runner import run_bat

# ---------------------------------------------------------------------------
# Load time log directory
# ---------------------------------------------------------------------------
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_LOG_DIR      = os.path.join(_PROJECT_ROOT, 'logs', 'LoadTimeProcess')
os.makedirs(_LOG_DIR, exist_ok=True)


# ---------------------------------------------------------------------------
# Internal helpers  (conn passed explicitly — safe for parallel workers)
# ---------------------------------------------------------------------------

def _get_file_location(pillar, conn):
    col = f'FILELOCATION_{pillar.strip().upper()}'
    try:
        val = fetch_scalar(conn, f'SELECT DISTINCT {col} FROM STAGE')
        return str(val).strip() if val else None
    except Exception as exc:
        print_warning(f'Could not read {col} from STAGE: {exc}')
        return None


def _build_search_prefix(source_file_name):
    """Replace {Stage} placeholder with the correct mock value."""
    mock_value = session.prev_mock if (session.is_pre_mock and session.prev_mock) else session.stage
    return re.sub(r'\{[Ss][Tt][Aa][Gg][Ee]\}', mock_value, source_file_name)


def _verify_load(table_name, conn):
    try:
        count = fetch_scalar(conn, f'SELECT COUNT(*) FROM {table_name}')
        count = int(count) if count is not None else 0
        return count > 0, count
    except Exception:
        return False, 0


def _update_file_import_status(table_name, status, conn):
    execute_non_query(
        conn,
        f"UPDATE SETUP_CONVERSION_PLAN_{session.stage} "
        f"SET FileImportStatus = '{status}' "
        f"WHERE Table_Name = '{table_name}'"
    )


def _fmt(seconds):
    m, s = int(seconds // 60), int(seconds % 60)
    return f'{m}:{s:02d}'


# ---------------------------------------------------------------------------
# Single-record load  (runs in a worker thread with its own conn)
# ---------------------------------------------------------------------------

def _load_record(rec, conn):
    table_name   = rec['Table_Name'].strip()
    pillar       = rec['Pillar'].strip()
    source_file  = rec['SourceFileName'].strip()
    import_prog  = rec['ImportProgram'].strip().replace('{stage}', session.stage)
    data_sources = (rec['Data_Sources'] or '').strip()

    start    = time.time()
    start_ts = datetime.now()

    result = {
        'table':    table_name,
        'file':     '--',
        'rows':     '--',
        'status':   'PENDING',
        'duration': '--',
        'start_ts': start_ts,
        'end_ts':   start_ts,
    }

    # -- a. Resolve folder path ------------------------------------------
    folder = _get_file_location(pillar, conn)
    if not folder:
        result.update(status='SKIPPED -- no folder path',
                      end_ts=datetime.now(), duration=_fmt(time.time() - start))
        return result

    # -- b. Find latest matching file ------------------------------------
    search_prefix = _build_search_prefix(source_file)
    filename      = find_latest_file(folder, search_prefix)
    if not filename:
        result.update(file='NOT FOUND', status='SKIPPED -- file not found',
                      end_ts=datetime.now(), duration=_fmt(time.time() - start))
        return result

    result['file'] = filename

    # -- c. Call ImportProgram (silent — board shows status) -------------
    exit_code, _ = run_bat(import_prog, filename, data_sources, verbose=False)

    # -- d. Post-load verification ---------------------------------------
    loaded, count = _verify_load(table_name, conn)
    result['rows'] = f'{count:,}'

    elapsed          = time.time() - start
    result['end_ts'] = datetime.now()
    result['duration'] = _fmt(elapsed)

    if exit_code == 0 and loaded:
        _update_file_import_status(table_name, 'Y', conn)
        result['status'] = 'SUCCESS'
    else:
        _update_file_import_status(table_name, 'N', conn)
        result['status'] = (f'FAILED -- exit code ({exit_code})'
                            if exit_code != 0 else 'FAILED -- empty after load')

    return result


# ---------------------------------------------------------------------------
# Worker  (opens its own DB connection, updates the LiveBoard)
# ---------------------------------------------------------------------------

def _worker(rec, board):
    table_name = rec['Table_Name'].strip()
    board.update(table_name, 'ACTIVE')
    conn = get_connection()
    try:
        result = _load_record(rec, conn)
        board.update(table_name, result['status'], result['duration'])
        return result
    except Exception as exc:
        board.update(table_name, 'FAILED', '--')
        return {
            'table': table_name, 'file': '--', 'rows': '--',
            'status': f'FAILED -- exception: {exc}', 'duration': '--',
            'start_ts': datetime.now(), 'end_ts': datetime.now(),
        }
    finally:
        try:
            conn.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Load time log writer
# ---------------------------------------------------------------------------

def _write_load_log(results, total_start, total_end, workers):
    ts       = datetime.now().strftime('%Y%m%d_%H%M%S')
    filepath = os.path.join(_LOG_DIR, f'load_{session.module}_{session.stage}_{ts}.log')

    success  = sum(1 for r in results if r['status'] == 'SUCCESS')
    failed   = sum(1 for r in results if 'FAILED'  in r['status'])
    skipped  = sum(1 for r in results if 'SKIPPED' in r['status'])

    lines = [
        'ERP Conversion Orchestrator -- Load Time Log',
        '=' * 70,
        f'Stage    : {session.stage}',
        f'Module   : {session.module}',
        f'Date     : {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}',
        f'Workers  : {workers}',
        '=' * 70, '',
    ]
    for r in results:
        s_str = r['start_ts'].strftime('%H:%M:%S') if isinstance(r['start_ts'], datetime) else '--'
        e_str = r['end_ts'].strftime('%H:%M:%S')   if isinstance(r['end_ts'],   datetime) else '--'
        lines += [
            f'[{s_str}] START   {r["table"]}',
            f'            File  : {r["file"]}',
            f'[{e_str}]  DONE    {r["table"]}',
            f'            Status: {r["status"]}  |  Rows: {r["rows"]}  |  Duration: {r["duration"]}',
            '',
        ]
    lines += [
        '=' * 70, 'SUMMARY',
        f'  Total      : {len(results)}',
        f'  SUCCESS    : {success}',
        f'  FAILED     : {failed}',
        f'  SKIPPED    : {skipped}',
        f'  Total time : {_fmt(total_end - total_start)}',
        '=' * 70,
    ]
    try:
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines))
        print_info(f'Load log -> {filepath}')
    except Exception as exc:
        print_warning(f'Could not write load log: {exc}')


# ---------------------------------------------------------------------------
# Phase queries  (main thread — uses session.conn)
# ---------------------------------------------------------------------------

def _query_pending():
    return fetch_all(
        session.conn,
        f"SELECT DISTINCT Table_Name, Pillar, SourceFileName, ImportProgram, Data_Sources "
        f"FROM SETUP_CONVERSION_PLAN_{session.stage} "
        f"WHERE ISNULL(FileImportStatus, 'N') = 'N' "
        f"  AND Pillar <> 'Setup' AND Module = '{session.module}' "
        f"  AND LOAD_REQUIRED = 'Y' AND LOAD_ON_LAST_LOAD_TABLE <> 'N'"
    )


def _query_loaded():
    return fetch_all(
        session.conn,
        f"SELECT DISTINCT Table_Name, Pillar, SourceFileName, ImportProgram, Data_Sources "
        f"FROM SETUP_CONVERSION_PLAN_{session.stage} "
        f"WHERE FileImportStatus = 'Y' "
        f"  AND Pillar <> 'Setup' AND Module = '{session.module}' "
        f"  AND LOAD_REQUIRED = 'Y' AND LOAD_ON_LAST_LOAD_TABLE <> 'N'"
    )


def _find_reload_candidates(loaded_records):
    candidates = []
    for rec in loaded_records:
        table_name = rec['Table_Name'].strip()
        folder     = _get_file_location(rec['Pillar'].strip(), session.conn)
        if not folder:
            continue
        latest = find_latest_file(folder, _build_search_prefix(rec['SourceFileName'].strip()))
        if not latest:
            continue
        processed = fetch_scalar(
            session.conn,
            f"SELECT Processed_File FROM LAST_LOAD_BY_TABLE_VW WHERE TABLE_NAME = '{table_name}'"
        )
        if processed and latest.upper() != str(processed).strip().upper():
            candidates.append((rec, latest, str(processed).strip()))
    return candidates


# ---------------------------------------------------------------------------
# Main step entry point
# ---------------------------------------------------------------------------

def run():
    print_step_header('S02', 'LOAD STAGING FILES')
    print_info(f'Stage  : {session.stage}')
    print_info(f'Module : {session.module}')
    if session.is_pre_mock:
        print_warning(f'PRE mock -- file search uses prev_mock: {session.prev_mock}')
    print_separator()

    # -- Phase 1A: pending records ----------------------------------------
    print_info('Querying pending tables...')
    pending    = _query_pending()
    print_info(f'Pending tables to load: {len(pending)}')

    # -- Phase 1B: newer file check ---------------------------------------
    print_info('Checking already-loaded tables for newer files...')
    candidates = _find_reload_candidates(_query_loaded())

    to_reload = []
    if candidates:
        display_items = [
            f'{rec["Table_Name"].strip():<45}  loaded: {old:<50}  newer: {new}'
            for rec, new, old in candidates
        ]
        print_warning(f'{len(candidates)} table(s) have newer files available.')
        selected     = select_multiple_from_list(
            'Select tables to reload (ENTER to skip all)', display_items
        )
        selected_set = set(selected)
        to_reload    = [candidates[i][0] for i, d in enumerate(display_items) if d in selected_set]

    all_records = list(pending) + to_reload
    if not all_records:
        print_info('No tables pending load for this module and stage.')
        return

    # -- Worker count -----------------------------------------------------
    raw = prompt('Parallel workers', default=str(PARALLEL_LOAD_WORKERS))
    try:
        workers = max(1, int(raw))
    except (ValueError, TypeError):
        workers = PARALLEL_LOAD_WORKERS

    print_separator()
    print_info(f'Starting {len(all_records)} table(s) with {workers} parallel worker(s)...')
    print()

    # -- Phase 2: parallel load with LiveBoard ----------------------------
    tables      = [r['Table_Name'].strip() for r in all_records]
    board       = LiveBoard(tables, workers)
    total_start = time.time()
    results_map = {}

    board.start()

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(_worker, rec, board): i
                   for i, rec in enumerate(all_records)}
        for future in as_completed(futures):
            idx = futures[future]
            try:
                results_map[idx] = future.result()
            except Exception as exc:
                results_map[idx] = {
                    'table': all_records[idx]['Table_Name'].strip(),
                    'file': '--', 'rows': '--',
                    'status': f'FAILED -- unhandled: {exc}',
                    'duration': '--',
                    'start_ts': datetime.now(), 'end_ts': datetime.now(),
                }

    board.stop()
    print()  # blank line after board

    total_end      = time.time()
    total_duration = _fmt(total_end - total_start)
    results        = [results_map[i] for i in range(len(all_records))]

    # -- Phase 3: summary -------------------------------------------------
    headers = ['Table Name', 'File', 'Rows', 'Status', 'Duration']
    rows    = [[r['table'], r['file'], r['rows'], r['status'], r['duration']] for r in results]
    print_table(headers, rows, status_col=3)

    success = sum(1 for r in results if r['status'] == 'SUCCESS')
    failed  = sum(1 for r in results if 'FAILED'  in r['status'])
    skipped = sum(1 for r in results if 'SKIPPED' in r['status'])

    print_info(f'Total: {len(results)}  |  SUCCESS: {success}  |  FAILED: {failed}  |  SKIPPED: {skipped}')
    print_info(f'Total load time: {total_duration}')
    print_separator()

    # -- Write log and notify --------------------------------------------
    _write_load_log(results, total_start, total_end, workers)

    add_notification(
        f'Load {session.module}/{session.stage}  |  '
        f'SUCCESS:{success}  FAILED:{failed}  SKIPPED:{skipped}  |  Time: {total_duration}',
        level='ok' if failed == 0 else 'warn'
    )
