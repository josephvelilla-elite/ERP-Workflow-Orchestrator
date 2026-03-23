# ---------------------------------------------------------------------------
# S03 — Validation To Source: per-module configuration
#
# bat_path      : Full path to the validation report .bat file.
# module_answer : Response sent to the "Enter module" prompt inside the .bat.
# sp_name       : Stored procedure executed after each SQL script group.
# sp_program    : Value passed as @Validation_Program to the SP.
# ---------------------------------------------------------------------------

S03_MODULE_CONFIG = {
    'PPM': {
        'bat_path':     r'D:\Hacienda ERP Data Validation\HCM\HCM Validation Report with Pivot Table v2.bat',
        'module_answer': 'Projects',
        'sp_name':       'SP_FSCM_INSERT_VALIDATION_ERRORS',
        'sp_program':    'Projects',
    },
}
