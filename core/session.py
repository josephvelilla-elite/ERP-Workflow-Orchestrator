# ---------------------------------------------------------------------------
# Global session state
# Modified by utils/mock_helper.py and main.py
# All other modules read from here via: import core.session as session
# ---------------------------------------------------------------------------

stage           = None   # Full mock from AskMock()         e.g. "MOCK13PRE"
prev_mock       = None   # STAGE.PrevMock — only set if PRE  e.g. "MOCK12"
is_pre_mock     = False  # True when "PRE" in stage
module          = None   # Selected module                   e.g. "PPM"
db_current_mock = None   # Current value of STAGE.STAGE in DB
conn            = None   # Single pyodbc connection, kept open for session

# ---------------------------------------------------------------------------
# Notification center
# Populated by steps; rendered in print_header() after every screen clear.
# Each entry: {'level': 'ok' | 'warn' | 'info', 'msg': str}
# ---------------------------------------------------------------------------
notifications   = []

# ---------------------------------------------------------------------------
# Live activity slot
# Single mutable dict shown above notifications while a workflow is running.
# Set via set_live_activity(); cleared via clear_live_activity() in core.ui.
# {'level': 'ok' | 'warn' | 'info', 'msg': str}  or  None
# ---------------------------------------------------------------------------
live_activity   = None
