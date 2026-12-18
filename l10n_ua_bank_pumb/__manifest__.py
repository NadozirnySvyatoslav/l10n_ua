{
    'name': 'Ukraine - PUMB Integration',
    'version': '20.0.2.0.0',
    'category': 'Accounting/Localization',
    'summary': 'PUMB Open Banking API (NextGenPSD2): consents and bank statements',
    'description': """
Ukraine PUMB Integration
========================

PUMB bank profile for the Open Banking provider (Berlin Group NextGenPSD2,
NBU open banking standard):

* mTLS connection with an open banking certificate (QWAC)
* Account access consent: creation, confirmation in PUMB Online
  (SCA DECOUPLED), status refresh and revocation
* Automatic bank statement import (booked transactions, paginated)
* Sandbox and production environments

Since 20.0.2.0.0 the connection logic lives in l10n_ua_bank_openbanking;
this module ships the PUMB profile (addresses and limits) and migrates
existing PUMB accounts, their certificate, key and consent.
    """,
    'author': 'Svyatoslav Nadozirny',
    'website': 'https://1c-to-odoo.many2one.online',
    'license': 'LGPL-3',
    'depends': [
        'l10n_ua_bank_openbanking',
    ],
    'data': [
        'data/l10n_ua_bank_profile_pumb.xml',
    ],
    'demo': [],
    'images': ['static/description/banner.png'],
    'installable': True,
    'application': False,
    'auto_install': False,
    'price': 0,
    'currency': 'EUR',
}
