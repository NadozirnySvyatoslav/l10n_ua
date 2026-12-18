"""Правила кор. рахунку для рядків виписки: стартове правило «Комісія банку»."""

from odoo import SUPERUSER_ID, api

from odoo.addons.l10n_ua_bank_sync.hooks import create_default_counterpart_rules


def migrate(cr, version):
    if not version:
        return
    create_default_counterpart_rules(api.Environment(cr, SUPERUSER_ID, {}))
