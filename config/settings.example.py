import sys

# ---------------------------------------------------------------------------
# Database
# Copy this file to settings.py and fill in the values for your environment.
# ---------------------------------------------------------------------------
DB_CONNECTION_STRING = (
    'Driver={SQL Server};'
    'Server=<DB_SERVER_IP>;'
    'Database=<DB_NAME>;'
    'Trusted_Connection=yes;'
)

# ---------------------------------------------------------------------------
# Parallel load workers
# Number of tables loaded simultaneously during S02.
# ---------------------------------------------------------------------------
PARALLEL_LOAD_WORKERS = 3

# ---------------------------------------------------------------------------
# Shared HCM functions library
# ---------------------------------------------------------------------------
HCM_FUNCTIONS_PATH = r'<PATH_TO_HCM_FUNCTIONS>'
if HCM_FUNCTIONS_PATH not in sys.path:
    sys.path.append(HCM_FUNCTIONS_PATH)
