import pyodbc
from config.settings import DB_CONNECTION_STRING


def get_connection():
    """Open and return a new pyodbc connection."""
    return pyodbc.connect(DB_CONNECTION_STRING)


def fetch_all(conn, query):
    """Execute query and return all rows as a list of dicts."""
    cursor = conn.cursor()
    cursor.execute(query)
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def fetch_one(conn, query):
    """Execute query and return the first row as a dict, or None."""
    cursor = conn.cursor()
    cursor.execute(query)
    columns = [col[0] for col in cursor.description]
    row = cursor.fetchone()
    return dict(zip(columns, row)) if row else None


def fetch_scalar(conn, query):
    """Execute query and return the first column of the first row, or None."""
    cursor = conn.cursor()
    cursor.execute(query)
    row = cursor.fetchone()
    return row[0] if row else None


def execute_non_query(conn, query):
    """Execute a DML statement and commit."""
    cursor = conn.cursor()
    cursor.execute(query)
    conn.commit()
