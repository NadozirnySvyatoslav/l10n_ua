{
    'name': 'Ukraine - Sense Bank Statements',
    'version': '20.0.1.0.0',
    'category': 'Accounting/Localization',
    'summary': 'Сенс Банк: профіль банку для імпорту виписки з Sense Business Online (iFOBS)',
    'description': """
Ukraine - Sense Bank Statements
=================================

Профіль банку «Сенс Банк» (МФО 300346) для синхронізації рахунків (ADR 0017, #788):
канал «файл з клієнт-банку» (Sense Business Online (iFOBS)). Вибір банку в налаштуванні рахунку підставляє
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
        'data/l10n_ua_bank_profile_sense.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
    'price': 0,
    'currency': 'EUR',
}
