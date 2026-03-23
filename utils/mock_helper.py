import core.session as session
from core.db import fetch_one


def initialize_mock_session(stage):
    """
    Called after AskMock() returns a stage value.
    Populates all mock-related session variables:
      - session.stage
      - session.is_pre_mock
      - session.db_current_mock  (STAGE.STAGE — what AskMock reads as current)
      - session.prev_mock        (STAGE.PrevMock — only used when is_pre_mock is True)
    """
    session.stage       = stage.strip()
    session.is_pre_mock = 'PRE' in session.stage.upper()

    row = fetch_one(
        session.conn,
        "SELECT trim(STAGE) AS STAGE, trim(PrevMock) AS PrevMock FROM STAGE"
    )

    if row:
        session.db_current_mock = str(row['STAGE']).strip()
        session.prev_mock       = str(row['PrevMock']).strip() if session.is_pre_mock else None
    else:
        session.db_current_mock = session.stage
        session.prev_mock       = None
