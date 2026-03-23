# ERP Conversion Orchestrator — Claude Instructions

## Purpose

This project is a terminal-based Python automation tool that orchestrates the
full ERP data conversion workflow for Hacienda ERP (Puerto Rico Department of
Treasury). It replaces manual execution of SQL scripts and CSV import programs.

The program is actively in development and used in production conversion cycles
(MOCKs). Stability is critical — do not modify working code without explicit
user approval.

---

## Project Structure

```
run.bat                         Entry point (double-click to launch)
main.py                         Main menu loop, session bootstrap
config/
  settings.py                   DB connection string, HCM path, worker count
  workflow_steps.py             Ordered SQL step definitions per module
  workflow_validations.py       Pre-execution table/view check requirements
core/
  session.py                    Global state (stage, module, conn, notifications, live_activity)
  db.py                         DB helpers: get_connection, fetch_all, fetch_one, fetch_scalar, execute_non_query
  ui.py                         All terminal output, LiveBoard, prompts, notification center
steps/
  s02_load_staging.py           S02: parallel CSV file loading into staging tables
  s04_conversion.py             S04: full SQL conversion workflow execution
utils/
  mock_helper.py                Reads STAGE table after AskMock(), sets session vars
  file_finder.py                Finds latest CSV file by prefix + date suffix
  bat_runner.py                 Subprocess runner for .bat import programs
logs/
  LoadTimeProcess/              S02 load time logs
  WorkflowExecution/            S04 workflow execution logs
USER_GUIDE.txt                  End-user documentation
```

---

## Technology Stack

- **Python 3.8+** — no GUI, terminal only
- **pyodbc** — SQL Server connectivity (Trusted Connection, no credentials)
- **colorama** — ANSI color output
- **Database**: SQL Server at 10.0.151.32, Database: Hacienda_ERP
- **Connection string**: `Driver={SQL Server};Server=10.0.151.32;Database=Hacienda_ERP;Trusted_Connection=yes;`
- **HCM Functions**: External library at `D:\Hacienda ERP Import Programs\Functions` — provides `AskMock()`

---

## Core Concepts

### Mock / Stage System
- `session.stage` — the active mock (e.g., `MOCK13PRE`, `MOCK13`)
- Used in all table names, SQL script paths, and file search prefixes
- `{stage}` is a literal placeholder in `SCRIPT_PATH` column and `workflow_steps.py` — replaced at runtime
- PRE mock (stage contains "PRE"): `session.prev_mock` is used ONLY for CSV file search prefix. Everything else (DB tables, SQL paths, prompts) uses `session.stage`
- `session.db_current_mock` — current value of `STAGE.STAGE` in the DB (what the import programs see as current)

### Key Database Tables
- `STAGE` — single-row table: `STAGE`, `PrevMock`, `FILELOCATION_{Pillar}` columns
- `SETUP_CONVERSION_PLAN_{stage}` — drives S02 load and S04 pre-checks
- `SETUP_CONVERSION_WORKFLOW_CONFIGURATION_{stage}` — S04 step registry, auto-created/seeded on first run
- `LAST_LOAD_BY_TABLE_VW` — used to detect newer CSV files in S02

### Session State (core/session.py)
```python
stage           # Full mock string, e.g. "MOCK13PRE"
prev_mock       # Previous mock — set only when is_pre_mock is True
is_pre_mock     # True when "PRE" in stage
module          # Selected module, e.g. "PPM"
db_current_mock # Current STAGE.STAGE value from DB
conn            # Single pyodbc connection, open for entire session
notifications   # List of {level, msg} — rendered in header after every clear()
live_activity   # Single {level, msg} dict or None — live workflow status slot
```

---

## S02 — Load Staging Files

- Queries `SETUP_CONVERSION_PLAN_{stage}` for pending tables (FileImportStatus != 'Y')
- Detects newer CSV files for already-loaded tables via `LAST_LOAD_BY_TABLE_VW`
- Parallel loading via `ThreadPoolExecutor` — each worker opens its own DB connection
- `LiveBoard` displays live per-table status using ANSI cursor movement (`\033[nA`)
- `bat_runner.run_bat()` executes import `.bat` files with `verbose=False` during parallel loads
- Post-load: `SELECT COUNT(*) FROM {table}` — success requires exit_code=0 AND count>0
- Updates `FileImportStatus` to 'Y' (success) or 'N' (failure) in `SETUP_CONVERSION_PLAN_{stage}`
- Writes log to `logs/LoadTimeProcess/`
- Calls `add_notification()` with summary on completion

### bat_runner.py — Known Interactive Prompts
Detected by substring match (case-insensitive) against accumulated stdout:
- `"do you want override mock number"` → responds `"yes"` or `"no"` based on stage vs db_current_mock
- `"enter the new mock number"` → responds with stage stripped of "MOCK" prefix
- `"enter source (for tables)"` → responds with `Data_Sources` column value
- `"enter the csv file name"` → responds with resolved filename

Unrecognised `: ` endings (informational prints) are NOT sent a response.
Idle timeout: 30 seconds of silence → sends `\n` to unblock `pause`. No hard kill.

---

## S04 — Conversion Workflow

### Workflow Configuration Table
`SETUP_CONVERSION_WORKFLOW_CONFIGURATION_{stage}` columns:
`ID, MODULE_CODE, STEP_ORDER, STEP_NAME, SCRIPT_PATH, IS_ACTIVE, EXECUTE_ONCE, EXECUTION_STATUS, LAST_EXECUTED, DESCRIPTION`

Auto-created and seeded from `config/workflow_steps.py` on first S04 run if table is absent or empty for the module.

### S04 Sub-Menu
```
[1]  Run Workflow
[R]  Reset Execution Status
[X]  Back
```

`[R]` DELETE all module rows + re-INSERT from `workflow_steps.py` — resets status AND applies config changes.

### Six Phases
1. **Pre-execution checks** — tables (exist + count>0, except Pillar='Setup' which is existence only) and views (existence only). Config in `workflow_validations.py`.
2. **SQL file existence** — verifies every script exists; offers to copy from a source mock with automatic stage replacement.
3. **Mock reference analysis** — scans executable SQL only (strips `--` and `/* */` comments via `_strip_sql_comments()`). Foreign mocks listed; user maps replacements interactively. `[R]` option lets user review occurrences before deciding.
4. **Execute-once guard** — steps with `EXECUTE_ONCE='Y'` and `EXECUTION_STATUS='SUCCESS'` are skipped.
5. **Execution plan review** — table of all steps with RUN/SKIP actions; user confirms before proceeding.
6. **Execute** — sequential execution; GO splitter respects `/* */` block comments; per-step live timer thread (`\r` overwrite); updates `EXECUTION_STATUS` in DB; writes workflow log.

### SQL Execution Details
- `_split_sql_batches()` — line-by-line GO splitter tracking block comment state. GO inside `/* */` is treated as SQL text, not a separator.
- `_execute_sql_file()` — returns `[(batch_no, elapsed_seconds)]` list for log detail.
- `_write_workflow_log()` — writes to `logs/WorkflowExecution/` with per-step and per-batch timings.

---

## UI System (core/ui.py)

- `_print_lock` — `threading.Lock()` protecting all terminal output
- All status functions (`print_success`, `print_error`, etc.) use `_tprint()` (thread-safe)
- `print_header()` renders: header box → `_render_live_activity()` → `_render_notifications()`
- `add_notification(msg, level)` — appends to `session.notifications` (persistent for session)
- `set_live_activity(msg, level)` / `clear_live_activity()` — manages the single live slot
- `LiveBoard` — background thread redraws parallel load status every second using ANSI cursor movement

---

## Modules Configured

### PPM (19 steps)
Pre-execution validation in `workflow_validations.py` — tables and views required.
Steps defined in `workflow_steps.py` — steps 2 and 4 are EXECUTE_ONCE = 'Y'.

New modules can be added by appending to both `workflow_steps.py` and `workflow_validations.py`.

---

## Development Rules — READ BEFORE MAKING CHANGES

1. **Plan before implementing.** For any non-trivial change, present a plan and wait for user approval before writing code.

2. **Do not modify working code without approval.** If a bug fix or feature touches an existing working function, describe the impact and confirm before editing.

3. **One concern at a time.** Do not refactor, rename, or "clean up" code that was not part of the user's request.

4. **No speculative features.** Only implement what was explicitly asked. Do not add error handling, fallbacks, or extra options beyond the stated requirement.

5. **SQL changes are irreversible.** Any change that affects the database schema or live data (DROP, DELETE, UPDATE, INSERT) must be presented as a SQL script for the user to review and run manually — unless the user explicitly asks the program to do it.

6. **Thread safety is established.** All terminal output goes through `_tprint()` with `_print_lock`. Do not add bare `print()` calls in code that may run on a background thread.

7. **Session connection is shared.** `session.conn` is the main-thread connection. Parallel workers (S02) open and close their own connections via `get_connection()`. Do not use `session.conn` from worker threads.

8. **{stage} is a literal placeholder.** In `script_path` values and SQL content, `{stage}` is a string to be replaced at runtime — not a Python f-string expression. Be careful not to accidentally resolve it during string construction.

9. **PRE mock scope is narrow.** `session.prev_mock` is used ONLY to build the CSV file search prefix in S02. Do not apply it to folder paths, SQL content, DB queries, or import program prompts.

10. **Log to disk, not only to screen.** S02 and S04 both write structured log files. Any new major step should follow the same pattern.

---

## Known Issues / History

- GO splitter was fixed to ignore GO inside `/* */` block comments (prevents "Missing end comment mark" SQL errors)
- Mock reference scanner was fixed to strip `--` and `/* */` comments before scanning (prevents false positives from commented SQL)
- Import programs writing logs to project root was fixed by setting `cwd=_LOGS_DIR` in subprocess.Popen
- Informational prints ending in `: ` (e.g., "CSV file encoding:") were mistakenly sent `\n` — fixed by requiring pattern match against known prompts before responding
- Hard 600s kill timeout was removed; replaced with 30s idle `\n` to unblock `pause` without killing long-running imports
- `_reset_and_reseed()` in S04 was added because the workflow table only seeds when empty — updating `workflow_steps.py` alone does not update an existing table; `[R]` Reset must be used

---

## What Has NOT Been Built Yet

- S03 — Validations To Source (optional, deferred)
- S05 — Validations Before Oracle
- S06 — Recon Reports
- S07 — Generate CSV Files
