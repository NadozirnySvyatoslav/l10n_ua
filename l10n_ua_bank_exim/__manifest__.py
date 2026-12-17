{
    'name': 'Ukraine - Ukreximbank API Integration',
    'version': '19.0.1.0.0',
    'category': 'Accounting/Localization',
    'summary': 'Ukreximbank service API (EXIM API) for bank statements',
    'description': """
Ukraine Ukreximbank Integration
===============================

Service API of JSC Ukreximbank for ERP systems («Функціональна специфікація
сервісного API Банку», v1.1):

* login/password authorization with access and refresh tokens
* account list of the connection (ACCOUNT / InfoCommon)
* bank statement import (DOCUMENT / AccountStatement) with paging
* connection check (INFO / APIDealInfo)

The bank provides the API address, login and password after signing the
connection application. Extends l10n_ua_bank_sync.
    """,
    'author': 'Svyatoslav Nadozirny',
    'website': 'https://1c-to-odoo.many2one.online',
    'license': 'LGPL-3',
    'depends': [
        'l10n_ua_bank_sync',
    ],
    'data': [
        'views/l10n_ua_bank_exim_config_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
