"""Перерахунок назви запитів, перенесених на J1300208 міграцією 19.0.2.3.7 (#763).

19.0.2.3.7 змінила request_type сирим UPDATE в обхід ORM, тож збережене
поле name (compute від request_type) лишилось «…(J1300205, до 2026)…».
Тут перераховуємо name через ORM лише для запитів типу J1300208, у назві яких
досі стоїть старий код форми. Подані J1300205 не чіпаємо.
"""

import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        SELECT id
          FROM l10n_ua_tax_request
         WHERE request_type = 'j1300208'
           AND name LIKE %s
    """, ('%J1300205%',))
    ids = [row[0] for row in cr.fetchall()]
    if ids:
        env = api.Environment(cr, SUPERUSER_ID, {})
        requests = env['l10n_ua.tax.request'].browse(ids)
        requests.invalidate_recordset()
        env.add_to_compute(requests._fields['name'], requests)
        requests.flush_recordset(['name'])
    _logger.info('Tax request names recomputed for J1300208: %s', len(ids))
