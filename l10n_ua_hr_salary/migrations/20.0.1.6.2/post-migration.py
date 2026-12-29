"""Дія Сіті: ЄСВ — мінімальний страховий внесок, військовий збір — за загальною
ставкою (#678). Відкриті листки й чернетки авансів перераховуються, закриті
лишаються як є: їх виправляють уточненням.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    # #800: допомога з непрацездатності з 6-го дня і декретні входять до бази
    # ЄСВ (п. 1 ч. 1 ст. 7 Закону № 2464-VI). Записи під noupdate; змінюємо
    # лише власні записи модуля. Закриті листки не перераховуються.
    cr.execute("""
        UPDATE hr_accrual_type t
           SET is_esv_base = TRUE
          FROM ir_model_data d
         WHERE d.model = 'hr.accrual.type'
           AND d.module = 'l10n_ua_hr_salary'
           AND d.name IN ('accrual_type_sick_fss', 'accrual_type_maternity')
           AND d.res_id = t.id
           AND t.is_esv_base IS NOT TRUE
     RETURNING t.code
    """)
    _logger.info('Accrual types now in the contribution base: %s',
                 ', '.join(row[0] for row in cr.fetchall()) or 'none')

    env = api.Environment(cr, SUPERUSER_ID, {})
    payslips = env['hr.payslip'].search([
        ('is_diia_city', '=', True), ('state', 'in', ('draft', 'verify'))])
    payslips._compute_amounts()
    advances = env['hr.salary.advance'].search([('state', '=', 'draft')])
    advances._compute_taxes()
    _logger.info('Дія Сіті: перераховано відкритих листків: %s', len(payslips))
