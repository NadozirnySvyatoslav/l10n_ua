"""Договір платежу — на його проводку (#714).

Досі договір лишався тільки на платежі, тож у взаєморозрахунках і в акті
звірки за договором оплат не було. Проводки, де договір уже вказано, не
чіпаємо.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {'tracking_disable': True})
    payments = env['account.payment'].search([
        ('l10n_ua_agreement_id', '!=', False),
        ('move_id', '!=', False),
        ('move_id.l10n_ua_agreement_id', '=', False),
    ])
    for agreement, group in payments.grouped('l10n_ua_agreement_id').items():
        group.move_id.write({'l10n_ua_agreement_id': agreement.id})
    _logger.info('l10n_ua_agreement_account 19.0.2.0.1: договір проставлено на '
                 'проводки %s платежів', len(payments))
