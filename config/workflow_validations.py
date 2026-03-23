# ---------------------------------------------------------------------------
# Pre-execution validation requirements per module for S04 workflow.
# {stage} in object names is replaced at runtime with session.stage.
#
# 'tables' : must exist AND COUNT(*) > 0
# 'views'  : existence check only (no row count)
# 'import_tables_from_plan' : if True, also dynamically check all tables from
#            SETUP_CONVERSION_PLAN_{stage} WHERE Module='{module}' AND LOAD_REQUIRED='Y'
#
# To add a new module: add a new key with its validation requirements.
# ---------------------------------------------------------------------------

WORKFLOW_VALIDATIONS = {
    'PPM': {
        'tables': [
            'PERSON3_{stage}_VW',
            'HCM_PERSON_NAME_{stage}_ALL',
            'HCM_PERSON_ASSIGNMENT_{stage}_ALL',
            'HCM_PERSON_EMAIL_{stage}_ALL',
            'SCM_PURCHASE_ORDER_LINE_DISTRIBUTION_{stage}_FIMAS',
            'SCM_PURCHASE_ORDER_LINE_DISTRIBUTION_{stage}_ASSMCA',
            'SCM_PURCHASE_ORDER_LINE_DISTRIBUTION_{stage}_HACIENDA',
            'SCM_PURCHASE_ORDER_LINE_DISTRIBUTION_{stage}_SALUD',
            'SCM_PURCHASE_ORDER_LINE_DISTRIBUTION_{stage}_SIFDE',
            'FIN_PROJECT_SUB_ACCOUNT_{stage}_SALUD',
            'FIN_PROJECT_SUB_ACCOUNT_NOA_{stage}_SALUD',
        ],
        'import_tables_from_plan': True,
        'views': [
            'FILEVAL_FIN_PG_064_ASSMCA_TRANSFORMED_{stage}_VW',
            'FILEVAL_FIN_PG_064_FIMAS_TRANSFORMED_{stage}_VW',
            'FILEVAL_FIN_PG_064_SALUD_TRANSFORMED_{stage}_VW',
            'FILEVAL_FIN_PG_064_SIFDE_TRANSFORMED_{stage}_VW',
            'FILEVAL_FIN_PG_064_HACIENDA_TRANSFORMED_{stage}_VW',
            'FILEVAL_FIN_GL_BUDGET_19_SALUD_{stage}_VW',
            'FILEVAL_FIN_GL_BUDGET_13_SALUD_{stage}_VW',
            'FILEVAL_FIN_GL_BUDGET_19_SIFDE_{stage}_VW',
            'FILEVAL_FIN_GL_BUDGET_13_SIFDE_{stage}_VW',
        ],
    },
    # Add new modules here:
    # 'GL': { 'tables': [...], 'views': [...], 'import_tables_from_plan': True },
}
