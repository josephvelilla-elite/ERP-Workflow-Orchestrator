import os
import re
import sys
import shutil
import threading
import time
from datetime import datetime

import core.session as session
from config.workflow_steps       import WORKFLOW_STEPS
from config.workflow_validations import WORKFLOW_VALIDATIONS
from core.db import fetch_all, fetch_scalar, execute_non_query
from core.ui import (
    print_step_header, print_success, print_error, print_warning,
    print_info, print_dim, print_separator, print_table,
    prompt, prompt_yes_no, add_notification,
    set_live_activity, clear_live_activity,
)

# Pattern to detect any MOCK reference in SQL files
_MOCK_RE = re.compile(r'MOCK\d+[A-Za-z]*', re.IGNORECASE)

# ---------------------------------------------------------------------------
# Workflow execution log directory
# ---------------------------------------------------------------------------
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_LOG_DIR      = os.path.join(_PROJECT_ROOT, 'logs', 'WorkflowExecution')
os.makedirs(_LOG_DIR, exist_ok=True)


# ===========================================================================
# Workflow table bootstrap
# ===========================================================================

def _workflow_table():
    return f'SETUP_CONVERSION_WORKFLOW_CONFIGURATION_{session.stage}'


def _table_exists_in_db(name):
    n = fetch_scalar(
        session.conn,
        f"SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME = '{name}'"
    )
    return int(n) > 0 if n else False


def _view_exists_in_db(name):
    n = fetch_scalar(
        session.conn,
        f"SELECT COUNT(*) FROM INFORMATION_SCHEMA.VIEWS WHERE TABLE_NAME = '{name}'"
    )
    return int(n) > 0 if n else False


def _ensure_workflow_table():
    """Create and seed SETUP_CONVERSION_WORKFLOW_CONFIGURATION_{stage} if needed."""
    tbl = _workflow_table()

    if not _table_exists_in_db(tbl):
        print_info(f'Creating {tbl}...')
        execute_non_query(session.conn, f"""
            CREATE TABLE {tbl} (
                ID               INT IDENTITY(1,1) PRIMARY KEY,
                MODULE_CODE      VARCHAR(50)    NOT NULL,
                STEP_ORDER       INT            NOT NULL,
                STEP_NAME        VARCHAR(500)   NOT NULL,
                SCRIPT_PATH      VARCHAR(1000)  NOT NULL,
                IS_ACTIVE        CHAR(1)        NOT NULL DEFAULT 'Y',
                EXECUTE_ONCE     CHAR(1)        NOT NULL DEFAULT 'N',
                EXECUTION_STATUS VARCHAR(50)    NULL,
                LAST_EXECUTED    DATETIME       NULL,
                DESCRIPTION      VARCHAR(1000)  NULL
            )
        """)
        print_success(f'{tbl} created.')

    count = fetch_scalar(
        session.conn,
        f"SELECT COUNT(*) FROM {tbl} WHERE MODULE_CODE = '{session.module}'"
    )
    if not count or int(count) == 0:
        steps = WORKFLOW_STEPS.get(session.module, [])
        if not steps:
            print_warning(f'No workflow steps defined for module {session.module} in config/workflow_steps.py')
            return False
        print_info(f'Seeding {len(steps)} workflow steps for {session.module}...')
        for s in steps:
            name = s['step_name'].replace("'", "''")
            path = s['script_path'].replace("'", "''")
            desc = s.get('description', '').replace("'", "''")
            execute_non_query(session.conn, f"""
                INSERT INTO {tbl}
                    (MODULE_CODE, STEP_ORDER, STEP_NAME, SCRIPT_PATH,
                     IS_ACTIVE, EXECUTE_ONCE, DESCRIPTION)
                VALUES (
                    '{session.module}', {s['step_order']}, '{name}', '{path}',
                    'Y', '{s["execute_once"]}', '{desc}'
                )
            """)
        print_success(f'Seeded {len(steps)} steps.')
    return True


def _load_workflow_steps():
    return fetch_all(
        session.conn,
        f"SELECT ID, MODULE_CODE, STEP_ORDER, STEP_NAME, SCRIPT_PATH, "
        f"       IS_ACTIVE, EXECUTE_ONCE, EXECUTION_STATUS, LAST_EXECUTED, DESCRIPTION "
        f"FROM {_workflow_table()} "
        f"WHERE MODULE_CODE = '{session.module}' AND IS_ACTIVE = 'Y' "
        f"ORDER BY STEP_ORDER"
    )


# ===========================================================================
# Phase 0 — Path resolution
# ===========================================================================

def _resolve(steps):
    for s in steps:
        s['resolved_path'] = s['SCRIPT_PATH'].replace('{stage}', session.stage)
    return steps


# ===========================================================================
# Phase 1 — Table & view existence / data checks
# ===========================================================================

def _get_import_tables():
    """Return list of (table_name, pillar) for all LOAD_REQUIRED tables in module."""
    rows = fetch_all(
        session.conn,
        f"SELECT DISTINCT Table_Name, Pillar FROM SETUP_CONVERSION_PLAN_{session.stage} "
        f"WHERE Module = '{session.module}' AND LOAD_REQUIRED = 'Y'"
    )
    return [(r['Table_Name'].strip(), (r['Pillar'] or '').strip()) for r in rows]


def _phase1_checks():
    validations = WORKFLOW_VALIDATIONS.get(session.module)
    if not validations:
        print_warning(f'No validation rules found for {session.module} in config/workflow_validations.py')
        return True   # no rules -> pass

    results = []

    # Static tables
    for tmpl in validations.get('tables', []):
        name   = tmpl.replace('{stage}', session.stage)
        exists = _table_exists_in_db(name)
        count  = 0
        if exists:
            c = fetch_scalar(session.conn, f'SELECT COUNT(*) FROM {name}')
            count = int(c) if c else 0
        passed = exists and count > 0
        results.append({'Object': name, 'Type': 'TABLE', 'Check': 'PASS' if passed else 'FAIL',
                        'Note': f'{count:,} rows' if exists else 'NOT FOUND'})

    # Dynamic import tables from plan
    if validations.get('import_tables_from_plan'):
        for name, pillar in _get_import_tables():
            exists      = _table_exists_in_db(name)
            is_setup    = pillar.upper() == 'SETUP'
            count       = 0
            if exists and not is_setup:
                c     = fetch_scalar(session.conn, f'SELECT COUNT(*) FROM {name}')
                count = int(c) if c else 0
            # Setup pillar: pass if exists only. Others: pass if exists + has rows.
            passed = exists if is_setup else (exists and count > 0)
            note   = ('Exists' if exists else 'NOT FOUND') if is_setup else \
                     (f'{count:,} rows' if exists else 'NOT FOUND')
            obj_type = 'TABLE (Setup)' if is_setup else 'TABLE (Import)'
            results.append({'Object': name, 'Type': obj_type,
                            'Check': 'PASS' if passed else 'FAIL',
                            'Note': note})

    # Views
    for vtmpl in validations.get('views', []):
        name   = vtmpl.replace('{stage}', session.stage)
        exists = _view_exists_in_db(name)
        results.append({'Object': name, 'Type': 'VIEW',
                        'Check': 'PASS' if exists else 'FAIL',
                        'Note': 'Exists' if exists else 'NOT FOUND'})

    headers = ['Object', 'Type', 'Check', 'Note']
    rows    = [[r['Object'], r['Type'], r['Check'], r['Note']] for r in results]
    print_table(headers, rows, status_col=2)

    failures = [r for r in results if r['Check'] == 'FAIL']
    if failures:
        print_error(f'{len(failures)} check(s) failed. Fix the above before running the workflow.')
        return False

    print_success('All pre-execution checks passed.')
    return True


# ===========================================================================
# Phase 2 — SQL file existence + copy from previous mock
# ===========================================================================

def _phase2_files(steps):
    missing = [s for s in steps if not os.path.isfile(s['resolved_path'])]

    if not missing:
        print_success('All SQL files found.')
        return True

    print_warning(f'{len(missing)} SQL file(s) not found:')
    for s in missing:
        print_info(f'  Step {s["STEP_ORDER"]:>2}: {s["resolved_path"]}')

    if not prompt_yes_no('Copy missing files from a previous mock?', default='yes'):
        print_error('Cannot proceed without all SQL files.')
        return False

    # Suggest prev_mock, allow override
    suggestion = session.prev_mock or session.db_current_mock or ''
    raw        = prompt(f'Source mock to copy from', default=suggestion)
    source_mock = raw.strip().upper()
    if not source_mock:
        print_error('No source mock entered.')
        return False

    copy_results = []
    for s in missing:
        src = s['resolved_path'].replace(session.stage, source_mock)
        # Case-insensitive attempt — try original replacement first
        found_src = src if os.path.isfile(src) else None
        if not found_src:
            # Try case-insensitive by checking directory listing
            dir_part  = os.path.dirname(src)
            base_part = os.path.basename(src)
            if os.path.isdir(dir_part):
                for fname in os.listdir(dir_part):
                    if fname.lower() == base_part.lower():
                        found_src = os.path.join(dir_part, fname)
                        break

        if found_src:
            os.makedirs(os.path.dirname(s['resolved_path']), exist_ok=True)
            shutil.copy2(found_src, s['resolved_path'])
            # Replace all references to source_mock with session.stage in copied file
            with open(s['resolved_path'], 'r', encoding='utf-8', errors='replace') as f:
                content = f.read()
            content = re.sub(re.escape(source_mock), session.stage, content, flags=re.IGNORECASE)
            with open(s['resolved_path'], 'w', encoding='utf-8') as f:
                f.write(content)
            copy_results.append((s['STEP_NAME'], 'COPIED'))
            print_success(f'Step {s["STEP_ORDER"]:>2}: copied and updated from {source_mock}')
        else:
            copy_results.append((s['STEP_NAME'], 'NOT FOUND'))
            print_error(f'Step {s["STEP_ORDER"]:>2}: not found in {source_mock} either')

    still_missing = [r for r in copy_results if r[1] == 'NOT FOUND']
    if still_missing:
        print_error(f'{len(still_missing)} file(s) could not be located. Provide them manually before proceeding.')
        return False

    return True


# ===========================================================================
# Phase 3 — Mock reference analysis & permanent replacement
# ===========================================================================

def _strip_sql_comments(line, in_block):
    """Strip SQL comments from a line, tracking block comment state.

    Returns (executable_portion, in_block_after).
    """
    result = []
    i = 0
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
                break  # rest of line is comment
            else:
                result.append(line[i])
                i += 1
    return ''.join(result), in_block


def _scan_mock_refs(steps):
    """Return dict: foreign_mock_upper -> [(resolved_path, line_no, line_text)]"""
    refs = {}
    for s in steps:
        if not os.path.isfile(s['resolved_path']):
            continue
        with open(s['resolved_path'], 'r', encoding='utf-8', errors='replace') as f:
            lines = f.readlines()
        in_block = False
        for line_no, line in enumerate(lines, 1):
            executable, in_block = _strip_sql_comments(line.rstrip(), in_block)
            if not executable.strip():
                continue
            for m in _MOCK_RE.finditer(executable):
                val = m.group().upper()
                if val != session.stage.upper():
                    refs.setdefault(val, []).append(
                        (s['resolved_path'], line_no, line.rstrip())
                    )
    return refs


def _phase3_mock_refs(steps):
    refs = _scan_mock_refs(steps)
    if not refs:
        print_success('No foreign mock references found in SQL files.')
        return True

    foreign_mocks = sorted(refs.keys())
    file_counts   = {m: len(set(p for p, _, _ in refs[m])) for m in foreign_mocks}

    print_warning(f'Workflow scripts reference stage values different from {session.stage}:')
    print_separator()
    for i, m in enumerate(foreign_mocks, 1):
        print_info(f'  [{i}]  {m:<20}  found in {file_counts[m]} file(s)  ({len(refs[m])} occurrence(s))')
    print_separator()

    # Build replacement mapping interactively
    mapping = {}
    print_info('Enter replacement for each foreign mock (ENTER to skip):')
    print_info('[R] + number to review references before deciding')
    print()

    i = 0
    while i < len(foreign_mocks):
        m   = foreign_mocks[i]
        raw = prompt(f'[{i+1}] Replace {m} with', default='').strip().upper()

        if raw == 'R':
            # Ask which mock to review
            r_raw = prompt(f'Enter number to review (1-{len(foreign_mocks)})', default=str(i+1)).strip()
            try:
                r_idx = int(r_raw) - 1
                if 0 <= r_idx < len(foreign_mocks):
                    _show_references(foreign_mocks[r_idx], refs[foreign_mocks[r_idx]])
            except (ValueError, TypeError):
                pass
            continue   # re-prompt same mock

        if raw:
            mapping[m] = raw
        i += 1

    if not mapping:
        print_info('No replacements selected — files left unchanged.')
        if prompt_yes_no('Continue without replacing?', default='yes'):
            return True
        return False

    # Show mapping summary and confirm
    print_separator()
    print_info('Replacement mapping:')
    for old, new in mapping.items():
        print_info(f'  {old}  ->  {new}')
    print_separator()

    if not prompt_yes_no('Apply these replacements permanently to SQL files?', default='yes'):
        print_info('Replacements cancelled.')
        return prompt_yes_no('Continue anyway?', default='no')

    files_updated = _apply_replacements(steps, mapping)
    print_success(f'{files_updated} file(s) updated.')

    # Re-scan to confirm no foreign mocks remain
    remaining = _scan_mock_refs(steps)
    if remaining:
        leftover = sorted(remaining.keys())
        print_warning(f'Foreign mocks still present after replacement: {", ".join(leftover)}')
        return prompt_yes_no('Continue anyway?', default='no')

    print_success('No foreign mock references remain.')
    return True


def _show_references(mock_val, occurrences):
    """Paginate through file references for a given mock value."""
    print_separator()
    print_info(f'References to {mock_val}:')
    page_size = 20
    for i, (path, line_no, line_text) in enumerate(occurrences, 1):
        fname = os.path.basename(path)
        print_dim(f'  {fname}  line {line_no:>4}:  {line_text[:100]}')
        if i % page_size == 0 and i < len(occurrences):
            raw = prompt('-- ENTER for more, [Q] to stop --', default='').strip().upper()
            if raw == 'Q':
                break
    print_separator()


def _apply_replacements(steps, mapping):
    files_updated = 0
    for s in steps:
        if not os.path.isfile(s['resolved_path']):
            continue
        with open(s['resolved_path'], 'r', encoding='utf-8', errors='replace') as f:
            original = f.read()
        content = original
        for old, new in mapping.items():
            content = re.sub(re.escape(old), new, content, flags=re.IGNORECASE)
        if content != original:
            with open(s['resolved_path'], 'w', encoding='utf-8') as f:
                f.write(content)
            files_updated += 1
    return files_updated


# ===========================================================================
# Phase 4 — EXECUTE_ONCE guard
# ===========================================================================

def _phase4_once(steps):
    for s in steps:
        if s['EXECUTE_ONCE'] == 'Y' and s['EXECUTION_STATUS'] == 'SUCCESS':
            s['_action'] = 'SKIP'
        else:
            s['_action'] = 'RUN'
    return steps


# ===========================================================================
# Phase 5 — User confirmation
# ===========================================================================

def _phase5_confirm(steps):
    headers = ['#', 'Step Name', 'Once', 'Action']
    rows    = [
        [str(s['STEP_ORDER']), s['STEP_NAME'][:60], s['EXECUTE_ONCE'], s['_action']]
        for s in steps
    ]
    print_table(headers, rows, status_col=3)

    active  = sum(1 for s in steps if s['_action'] == 'RUN')
    skipped = sum(1 for s in steps if s['_action'] == 'SKIP')
    print_info(f'Active steps: {active}  |  Skipped (already executed): {skipped}')
    print_separator()

    return prompt_yes_no('Proceed with workflow execution?', default='yes')


# ===========================================================================
# Phase 6 — Sequential SQL execution
# ===========================================================================

def _split_sql_batches(content):
    """Split SQL content on GO statements, ignoring GO inside comments."""
    _GO_RE = re.compile(r'^\s*GO\s*$', re.IGNORECASE)
    batches  = []
    current  = []
    in_block = False

    for line in content.splitlines():
        # Update block-comment state for this line (before deciding if it's GO)
        scan = line
        i    = 0
        line_in_block = in_block
        while i < len(scan):
            if in_block:
                if scan[i:i+2] == '*/':
                    in_block = False
                    i += 2
                else:
                    i += 1
            else:
                if scan[i:i+2] == '/*':
                    in_block = True
                    i += 2
                elif scan[i:i+2] == '--':
                    break  # rest of line is a comment — stop scanning
                else:
                    i += 1

        # A GO separator is only valid when the line is not inside a block comment
        # and is not preceded by an inline -- comment (line_in_block tracks state
        # at the START of the line; if it was already in a block, GO is inside it)
        if not line_in_block and _GO_RE.match(line):
            batch = '\n'.join(current).strip()
            if batch:
                batches.append(batch)
            current = []
        else:
            current.append(line)

    # Flush remaining lines
    batch = '\n'.join(current).strip()
    if batch:
        batches.append(batch)

    return batches


def _execute_sql_file(resolved_path):
    """Execute a SQL file against session.conn, splitting on GO.

    Returns list of (batch_no, elapsed_seconds) for each executed batch.
    """
    with open(resolved_path, 'r', encoding='utf-8', errors='replace') as f:
        content = f.read()

    batches      = _split_sql_batches(content)
    cursor       = session.conn.cursor()
    batch_timings = []

    for batch_no, batch in enumerate(batches, 1):
        t0 = time.time()
        cursor.execute(batch)
        session.conn.commit()
        batch_timings.append((batch_no, time.time() - t0))

    return batch_timings


def _update_step_status(step_id, status):
    execute_non_query(
        session.conn,
        f"UPDATE {_workflow_table()} "
        f"SET EXECUTION_STATUS = '{status}', LAST_EXECUTED = GETDATE() "
        f"WHERE ID = {step_id}"
    )


def _fmt(seconds):
    m, s = int(seconds // 60), int(seconds % 60)
    return f'{m}:{s:02d}'


# ---------------------------------------------------------------------------
# Step elapsed timer  (background thread, \r in-place update)
# ---------------------------------------------------------------------------

def _timer_thread(stop_event, label, idx, total, start_time):
    short = label[:52]
    while not stop_event.wait(1.0):
        elapsed = _fmt(time.time() - start_time)
        line    = f'  [>>] [{idx}/{total}]  {short:<52}  {elapsed}'
        sys.stdout.write(f'\r{line:<82}')
        sys.stdout.flush()
    # Clear the timer line when done
    sys.stdout.write(f'\r{" " * 82}\r')
    sys.stdout.flush()


# ---------------------------------------------------------------------------
# Workflow execution log writer
# ---------------------------------------------------------------------------

def _write_workflow_log(results, overall_start, overall_end):
    ts       = datetime.now().strftime('%Y%m%d_%H%M%S')
    filepath = os.path.join(_LOG_DIR, f'workflow_{session.module}_{session.stage}_{ts}.log')

    success  = sum(1 for r in results if r['status'] == 'SUCCESS')
    failed   = sum(1 for r in results if 'FAILED'  in r['status'])
    skipped  = sum(1 for r in results if 'SKIP'    in r['status'])

    lines = [
        'ERP Conversion Orchestrator -- Workflow Execution Log',
        '=' * 70,
        f'Stage   : {session.stage}',
        f'Module  : {session.module}',
        f'Date    : {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}',
        '=' * 70, '',
    ]

    for r in results:
        s_str = r['start_ts'].strftime('%H:%M:%S') if isinstance(r.get('start_ts'), datetime) else '--'
        e_str = r['end_ts'].strftime('%H:%M:%S')   if isinstance(r.get('end_ts'),   datetime) else '--'
        lines += [
            f'[{s_str}] START   Step {r["step"]} — {r["name"]}',
        ]
        for batch_no, batch_elapsed in r.get('batches', []):
            lines.append(f'            Batch {batch_no:>3}: {_fmt(batch_elapsed)}')
        lines += [
            f'[{e_str}]  DONE    Step {r["step"]}  |  Status: {r["status"]}  |  Duration: {r["duration"]}',
            '',
        ]

    lines += [
        '=' * 70,
        'SUMMARY',
        f'  Total steps : {len(results)}',
        f'  SUCCESS     : {success}',
        f'  FAILED      : {failed}',
        f'  SKIPPED     : {skipped}',
        f'  Total time  : {_fmt(overall_end - overall_start)}',
        '=' * 70,
    ]

    try:
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines))
        print_info(f'Workflow log -> {filepath}')
    except Exception as exc:
        print_warning(f'Could not write workflow log: {exc}')


# ---------------------------------------------------------------------------
# Phase 6 — Execute workflow steps
# ---------------------------------------------------------------------------

def _phase6_execute(steps):
    active_steps  = [s for s in steps if s['_action'] == 'RUN']
    total         = len(active_steps)
    results       = []
    overall_start = time.time()
    aborted       = False

    set_live_activity(
        f'Workflow {session.module}/{session.stage}  |  Starting {total} step(s)...',
        level='info',
    )

    for idx, s in enumerate(active_steps, 1):
        name    = s['STEP_NAME']
        path    = s['resolved_path']
        step_id = s['ID']
        start   = time.time()
        start_ts = datetime.now()

        # Update live activity slot
        set_live_activity(
            f'Workflow {session.module}/{session.stage}  |  '
            f'Step {idx}/{total}: {name[:45]}',
            level='info',
        )

        print_info(f'[{idx}/{total}] {name}')

        # Start per-step elapsed timer
        stop_event = threading.Event()
        timer      = threading.Thread(
            target=_timer_thread,
            args=(stop_event, name, idx, total, start),
            daemon=True,
        )
        timer.start()

        batch_timings = []
        try:
            batch_timings = _execute_sql_file(path)
            elapsed       = time.time() - start
            stop_event.set()
            timer.join()

            _update_step_status(step_id, 'SUCCESS')
            results.append({
                'step': str(s['STEP_ORDER']), 'name': name[:55],
                'status': 'SUCCESS', 'duration': _fmt(elapsed),
                'start_ts': start_ts, 'end_ts': datetime.now(),
                'batches': batch_timings,
            })
            print_success(f'Done  |  {_fmt(elapsed)}')

        except Exception as exc:
            elapsed = time.time() - start
            stop_event.set()
            timer.join()

            _update_step_status(step_id, 'FAILED')
            results.append({
                'step': str(s['STEP_ORDER']), 'name': name[:55],
                'status': 'FAILED', 'duration': _fmt(elapsed),
                'start_ts': start_ts, 'end_ts': datetime.now(),
                'batches': batch_timings,
            })
            print_error(f'Step {s["STEP_ORDER"]} failed: {exc}')
            print_dim(f'Error detail: {str(exc)[:200]}')
            print_separator()

            raw = prompt('[C] Continue to next step  |  [A] Abort workflow', default='C').strip().upper()
            if raw == 'A':
                for remaining in active_steps[idx:]:
                    results.append({
                        'step': str(remaining['STEP_ORDER']),
                        'name': remaining['STEP_NAME'][:55],
                        'status': 'SKIPPED -- aborted', 'duration': '--',
                        'start_ts': None, 'end_ts': None, 'batches': [],
                    })
                aborted = True
                break

        print_separator()

    # Skipped (EXECUTE_ONCE) steps
    for s in steps:
        if s['_action'] == 'SKIP':
            results.append({
                'step': str(s['STEP_ORDER']), 'name': s['STEP_NAME'][:55],
                'status': 'SKIPPED -- once', 'duration': '--',
                'start_ts': None, 'end_ts': None, 'batches': [],
            })

    results.sort(key=lambda r: int(r['step']))

    overall_end    = time.time()
    total_duration = _fmt(overall_end - overall_start)
    success = sum(1 for r in results if r['status'] == 'SUCCESS')
    failed  = sum(1 for r in results if 'FAILED' in r['status'])
    skipped = sum(1 for r in results if 'SKIP'   in r['status'])

    headers = ['#', 'Step Name', 'Status', 'Duration']
    rows    = [[r['step'], r['name'], r['status'], r['duration']] for r in results]
    print_table(headers, rows, status_col=2)

    print_info(f'Total: {len(results)}  |  SUCCESS: {success}  |  FAILED: {failed}  |  SKIPPED: {skipped}')
    print_info(f'Total workflow time: {total_duration}')

    _write_workflow_log(results, overall_start, overall_end)

    # Finalise notification center
    notif_level = 'ok' if (failed == 0 and not aborted) else 'warn'
    notif_msg   = (
        f'Conversion {session.module}/{session.stage}  |  '
        f'SUCCESS:{success}  FAILED:{failed}  SKIPPED:{skipped}  |  Time: {total_duration}'
    )
    clear_live_activity()
    add_notification(notif_msg, level=notif_level)


# ===========================================================================
# Reset workflow status
# ===========================================================================

def _reset_and_reseed():
    """Delete all module rows and re-seed from workflow_steps.py config."""
    tbl   = _workflow_table()
    steps = WORKFLOW_STEPS.get(session.module, [])
    if not steps:
        print_warning(f'No steps defined for {session.module} in config/workflow_steps.py.')
        return

    try:
        execute_non_query(
            session.conn,
            f"DELETE FROM {tbl} WHERE MODULE_CODE = '{session.module}'"
        )
        print_info(f'Deleted existing rows for {session.module}.')

        for s in steps:
            name = s['step_name'].replace("'", "''")
            path = s['script_path'].replace("'", "''")
            desc = s.get('description', '').replace("'", "''")
            execute_non_query(session.conn, f"""
                INSERT INTO {tbl}
                    (MODULE_CODE, STEP_ORDER, STEP_NAME, SCRIPT_PATH,
                     IS_ACTIVE, EXECUTE_ONCE, DESCRIPTION)
                VALUES (
                    '{session.module}', {s['step_order']}, '{name}', '{path}',
                    'Y', '{s["execute_once"]}', '{desc}'
                )
            """)

        print_success(f'Re-seeded {len(steps)} steps for {session.module} from config.')
    except Exception as exc:
        print_error(f'Reset failed: {exc}')


# ===========================================================================
# Main step entry point
# ===========================================================================

_S04_MENU = [
    ('1', 'Run Workflow'),
    ('R', 'Reset Execution Status'),
    ('X', 'Back'),
]


def run():
    print_step_header('S04', 'CONVERSION WORKFLOW')
    print_info(f'Stage  : {session.stage}')
    print_info(f'Module : {session.module}')
    print_separator()

    # -- Bootstrap workflow config table ----------------------------------
    print_info('Checking workflow configuration table...')
    if not _ensure_workflow_table():
        return

    # -- S04 sub-menu -----------------------------------------------------
    print_separator()
    for key, label in _S04_MENU:
        print_info(f'  [{key}]  {label}')
    print_separator()

    choice = prompt('Select option').strip().upper()

    if choice == 'X':
        return

    if choice == 'R':
        if prompt_yes_no(
            f'Delete and re-seed all {session.module}/{session.stage} workflow steps from config?',
            default='no'
        ):
            _reset_and_reseed()
        return

    # Default: choice == '1' or anything else → run workflow
    steps = _resolve(_load_workflow_steps())
    if not steps:
        print_warning(f'No active workflow steps found for {session.module} / {session.stage}.')
        return

    print_info(f'Loaded {len(steps)} workflow step(s).')
    print_separator()

    # -- Phase 1: pre-execution checks ------------------------------------
    print_info('PHASE 1 — Pre-execution table & view checks')
    print_separator()
    if not _phase1_checks():
        return

    # -- Phase 2: SQL file existence --------------------------------------
    print_info('PHASE 2 — SQL file existence check')
    print_separator()
    if not _phase2_files(steps):
        return

    # -- Phase 3: mock reference analysis ---------------------------------
    print_info('PHASE 3 — Mock reference analysis')
    print_separator()
    if not _phase3_mock_refs(steps):
        return

    # -- Phase 4: EXECUTE_ONCE guard --------------------------------------
    steps = _phase4_once(steps)

    # -- Phase 5: user confirmation ---------------------------------------
    print_info('PHASE 5 — Execution plan review')
    print_separator()
    if not _phase5_confirm(steps):
        print_info('Workflow execution cancelled.')
        return

    # -- Phase 6: execute -------------------------------------------------
    print_info('PHASE 6 — Executing workflow steps')
    print_separator()
    _phase6_execute(steps)
