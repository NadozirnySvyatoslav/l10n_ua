{
    'name': 'Ukraine - A-Bank Statements',
    'version': '20.0.1.0.0',
    'category': 'Accounting/Localization',
    'summary': 'А-Банк: профіль банку для імпорту виписки з клієнт-банк А-Банку для бізнесу',
    'description': """
Ukraine - A-Bank Statements
=============================

Профіль банку «А-Банк» (МФО 307770) для синхронізації рахунків (ADR 0017, #788):
канал «файл з клієнт-банку» (клієнт-банк А-Банку для бізнесу). Вибір банку в налаштуванні рахунку підставляє
профіль сам.

Формат файлу виписки ще не звірено зі зразком: імпорт за профілем зупиняється з поясненням,
чого бракує; до того використовуйте «Власний формат». Open Banking — коли банк опублікує
специфікацію (#789).
    """,
    'author': 'Svyatoslav Nadozirny',
    'website': 'https://1c-to-odoo.many2one.online',
    'license': 'LGPL-3',
    'depends': [
        'l10n_ua_bank_text',
    ],
    'data': [
        'data/l10n_ua_bank_profile_abank.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
    'price': 0,
    'currency': 'EUR',
}
