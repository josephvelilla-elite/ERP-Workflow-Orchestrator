import os
import re
from datetime import datetime


# Matches the trailing date/time suffix: _YYYYMMDD_HHMM (before any extension)
_DATE_PATTERN = re.compile(r'_(\d{8})_(\d{4})', re.IGNORECASE)


def find_latest_file(folder_path, search_prefix):
    """
    Scan `folder_path` for files whose base name (without extension) starts
    with `search_prefix` and contain a _YYYYMMDD_HHMM date suffix.

    Returns the filename (with extension) of the most recent match,
    or None if no matching file is found or the folder does not exist.

    Example:
        folder_path   = r'\\server\share\PPM'
        search_prefix = 'FIN_PROJECTS_CROSS_REFERENCES_MOCK12_SALUD'
        returns       = 'FIN_PROJECTS_CROSS_REFERENCES_MOCK12_SALUD_20260201_1045.csv'
    """
    if not os.path.isdir(folder_path):
        return None

    prefix_upper = search_prefix.strip().upper()
    best_file    = None
    best_dt      = None

    for fname in os.listdir(folder_path):
        base = os.path.splitext(fname)[0].upper()

        if not base.startswith(prefix_upper):
            continue

        # Extract the portion after the prefix to find the date stamp
        remainder = base[len(prefix_upper):]
        match = _DATE_PATTERN.search(remainder)
        if not match:
            continue

        try:
            dt = datetime.strptime(match.group(1) + match.group(2), '%Y%m%d%H%M')
        except ValueError:
            continue

        if best_dt is None or dt > best_dt:
            best_dt   = dt
            best_file = fname

    return best_file
