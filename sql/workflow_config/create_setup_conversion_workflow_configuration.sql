-- ---------------------------------------------------------------------------
-- SETUP_CONVERSION_WORKFLOW_CONFIGURATION_{stage}
-- Created automatically by the ERP Conversion Orchestrator on first S04 run.
-- This DDL is for reference only. The program handles creation dynamically.
-- {stage} is replaced at runtime with the selected mock (e.g. MOCK13PRE).
-- ---------------------------------------------------------------------------

CREATE TABLE SETUP_CONVERSION_WORKFLOW_CONFIGURATION_{stage} (
    ID               INT IDENTITY(1,1) PRIMARY KEY,
    MODULE_CODE      VARCHAR(50)    NOT NULL,
    STEP_ORDER       INT            NOT NULL,
    STEP_NAME        VARCHAR(500)   NOT NULL,
    SCRIPT_PATH      VARCHAR(1000)  NOT NULL,    -- always stores {stage} placeholder
    IS_ACTIVE        CHAR(1)        NOT NULL DEFAULT 'Y',
    EXECUTE_ONCE     CHAR(1)        NOT NULL DEFAULT 'N',
    EXECUTION_STATUS VARCHAR(50)    NULL,         -- NULL / SUCCESS / FAILED / SKIPPED
    LAST_EXECUTED    DATETIME       NULL,
    DESCRIPTION      VARCHAR(1000)  NULL
);
