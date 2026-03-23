# ---------------------------------------------------------------------------
# Workflow step definitions per module.
# {stage} in script_path is replaced at runtime with session.stage.
# Windows FS is case-insensitive so MOCK13PRE == Mock13Pre in paths.
#
# To add a new module: add a new key to WORKFLOW_STEPS with its step list.
# The program auto-creates and seeds SETUP_CONVERSION_WORKFLOW_CONFIGURATION_{stage}
# on the first S04 run for that module/stage combination.
# ---------------------------------------------------------------------------

WORKFLOW_STEPS = {
    'PPM': [
        {
            'step_order':  1,
            'step_name':   'Awards in PRIFAS for Agencies to confirm Sponsor Info',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\Prep\Awards in PRIFAS for Agencies to confirm Sponsor Info.sql',
            'execute_once': 'N',
            'description': 'Prep - Awards in PRIFAS for agency sponsor confirmation',
        },
        {
            'step_order':  2,
            'step_name':   'FSCM 02 Create PRIFAS Customer table with PRIFAS Awards data v1',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\Prep\FSCM 02 Create PRIFAS Customer table with PRIFAS Awards data v1.sql',
            'execute_once': 'Y',
            'description': 'Creates PRIFAS Customer table - execute once only',
        },
        {
            'step_order':  3,
            'step_name':   'PRIFAS Customer Create View v01',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\FIN\Not Delivered\CustomerAndSponsor\PRIFAS Customer Create View v01.sql',
            'execute_once': 'N',
            'description': 'FIN - PRIFAS Customer create view',
        },
        {
            'step_order':  4,
            'step_name':   'FSCM 08b Awards in PRIFAS for Agencies Outside PRIFAS to Distribute by Project-Task',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\Prep\FSCM 08b Awards in PRIFAS for Agencies Outside PRIFAS to Distribute by Project-Task.sql',
            'execute_once': 'Y',
            'description': 'Prep - Awards outside PRIFAS for project-task distribution',
        },
        {
            'step_order':  5,
            'step_name':   'FSCM 00 Certified (with Default Project) Project Distribution',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\Prep\FSCM 00 Certified (with Default Project) Project Distribution.sql',
            'execute_once': 'N',
            'description': 'Prep - Certified project distribution',
        },
        {
            'step_order':  6,
            'step_name':   'FSCM 03a Create View to Excluded Awards-Project Records',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\Prep\FSCM 03a Create View to Excluded Awards-Project Records.sql',
            'execute_once': 'N',
            'description': 'Prep - View for excluded awards-project records',
        },
        {
            'step_order':  7,
            'step_name':   'FSCM 03b Create View to Excluded Awards-Project Records w Reason for Exclusion',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\Prep\FSCM 03b Create View to Excluded Awards-Project Records w Reason for Exclusion.sql',
            'execute_once': 'N',
            'description': 'Prep - View with exclusion reasons',
        },
        {
            'step_order':  8,
            'step_name':   'FSCM 05 Project Distribution Preparation',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\Prep\FSCM 05 Project Distribution Preparation.sql',
            'execute_once': 'N',
            'description': 'Prep - Project distribution preparation',
        },
        {
            'step_order':  9,
            'step_name':   'FSCM 09 Principal Investigator and Project Manager Configuration',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\Prep\FSCM 09 Principal Investigator and Project Manager Configuration.sql',
            'execute_once': 'N',
            'description': 'Prep - PI and PM configuration',
        },
        {
            'step_order': 10,
            'step_name':  'Award Create View v01',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\FIN\Not Delivered\Projects\Award Create View v01.sql',
            'execute_once': 'N',
            'description': 'FIN - Award create view',
        },
        {
            'step_order': 11,
            'step_name':  'Projects Create View v01',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\FIN\Not Delivered\Projects\Projects Create View v01.sql',
            'execute_once': 'N',
            'description': 'FIN - Projects create view',
        },
        {
            'step_order': 12,
            'step_name':  'Project Tasks Create View v01',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\FIN\Not Delivered\Projects\Project Tasks Create View v01.sql',
            'execute_once': 'N',
            'description': 'FIN - Project tasks create view',
        },
        {
            'step_order': 13,
            'step_name':  'Award - Project Create View v01',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\FIN\Not Delivered\Projects\Award - Project Create View v01.sql',
            'execute_once': 'N',
            'description': 'FIN - Award-project create view',
        },
        {
            'step_order': 14,
            'step_name':  'Award - Funding Source Create View v01',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\FIN\Not Delivered\Projects\Award - Funding Source Create View v01.sql',
            'execute_once': 'N',
            'description': 'FIN - Award funding source create view',
        },
        {
            'step_order': 15,
            'step_name':  'Award - CFDA Create View v01',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\FIN\Not Delivered\Projects\Award - CFDA Create View v01.sql',
            'execute_once': 'N',
            'description': 'FIN - Award CFDA create view',
        },
        {
            'step_order': 16,
            'step_name':  'Award - Budget Period Create View v01',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\FIN\Not Delivered\Projects\Award - Budget Period Create View v01.sql',
            'execute_once': 'N',
            'description': 'FIN - Award budget period create view',
        },
        {
            'step_order': 17,
            'step_name':  'Award - Funding - Allocation - Award Budget Create View v01',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\FIN\Not Delivered\Projects\Award - Funding - Allocation - Award Budget Create View v01.sql',
            'execute_once': 'N',
            'description': 'FIN - Award funding allocation budget create view',
        },
        {
            'step_order': 18,
            'step_name':  'Project Team Members Create View v1',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\FIN\Not Delivered\Projects\Project Team Members Create View v1.sql',
            'execute_once': 'N',
            'description': 'FIN - Project team members create view',
        },
        {
            'step_order': 19,
            'step_name':  'Projects_Class_CreateView',
            'script_path': r'D:\Hacienda ERP Query Codes\{stage} Views and Validation\FIN\Not Delivered\Projects\Projects_Class_CreateView.sql',
            'execute_once': 'N',
            'description': 'FIN - Projects class create view',
        },
    ],
    # Add new modules here:
    # 'GL': [...],
    # 'AR': [...],
}
