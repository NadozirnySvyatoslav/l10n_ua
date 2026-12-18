"""Оновлення 20.0.1.5.1 (#786): А-Банк і Креді Агріколь у довіднику банків.

На `l10n_ua.bank` стоїть UNIQUE(mfo). Якщо користувач уже додав банк із
МФО 307770 чи 300614 вручну (без xml-id), завантаження даних спробувало б
створити другий запис, і оновлення впало б на унікальності.

Тому до завантаження даних прив'язуємо xml-id до наявного запису (зокрема
архівного) з noupdate=True: запис не змінюємо й не видаляємо, назва
користувача лишається. Якщо xml-id уже є — нічого не робимо.
"""

import logging

from odoo.addons.l10n_ua_account_base.tools.bank_xmlid import bind_bank_xmlids

_logger = logging.getLogger(__name__)

BANKS = {
    'bank_abank': '307770',
    'bank_credit_agricole': '300614',
}


def migrate(cr, version):
    if not version:
        return
    for name, bank_id in bind_bank_xmlids(cr, BANKS):
        _logger.info('#786: xml-id l10n_ua_account_base.%s прив\'язано до наявного '
                     'банку id=%s (МФО %s), запис не змінено', name, bank_id, BANKS[name])
