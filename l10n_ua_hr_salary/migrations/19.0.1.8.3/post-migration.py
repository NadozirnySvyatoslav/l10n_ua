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

    env = api.Environment(cr, SUPERUSER_ID, {})
    payslips = env['hr.payslip'].search([
        ('is_diia_city', '=', True), ('state', 'in', ('draft', 'verify'))])
    payslips._compute_amounts()
    advances = env['hr.salary.advance'].search([('state', '=', 'draft')])
    advances._compute_taxes()
    _logger.info('Дія Сіті: перераховано відкритих листків: %s', len(payslips))
