{
    'name': 'Ukraine - OTP Bank Statement Import',
    'version': '19.0.1.0.0',
    'summary': 'Імпорт виписок ОТП Банку з файлу Click OTPay (iFOBS): XLS / XLSX',
    'description': """
Імпорт виписки ОТП Банку (клієнт-банк Click OTPay, платформа iFOBS) з файлу
XLS / XLSX у банківський журнал на базі l10n_ua_bank_sync.

* Колонки шукаються за назвами в шапці (Дата, Дебет / Кредит, Кореспондент,
  ЄДРПОУ і рахунок кореспондента, Призначення, № документа, Рахунок, Валюта).
* Рахунок у файлі звіряється з IBAN журналу: файл на кілька рахунків — беруться
  лише рядки рахунку журналу; файл іншого рахунку або банку — відхиляється.
* Валюта рахунку у файлі має збігатися з валютою журналу.
* Повторний імпорт того самого файлу не дублює рядки.

API для юросіб ОТП Банк не надає — лише файл виписки (етап 1, #719).
    """,
    'category': 'Accounting/Localizations',
    'author': 'Svyatoslav Nadozirny',
    'website': 'https://1c-to-odoo.many2one.online',
    'license': 'LGPL-3',
    'depends': [
        'l10n_ua_bank_sync',
    ],
    'external_dependencies': {
        'python': ['xlrd', 'openpyxl'],
    },
    'data': [
        'views/l10n_ua_bank_otp_config_views.xml',
    ],
    'installable': True,
    'application': False,
}
