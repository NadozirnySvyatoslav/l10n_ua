from random import randint

from odoo import fields, models


class L10nUaAgreementTerminationReason(models.Model):
    _name = 'l10n_ua.agreement.termination.reason'
    _description = 'Agreement Termination Reason'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    legal_basis = fields.Char(
        string='Legal Basis', translate=True,
        help='Article of the Civil or Commercial Code, printed in the termination note.')
    active = fields.Boolean(default=True)


class L10nUaAgreementTag(models.Model):
    _name = 'l10n_ua.agreement.tag'
    _description = 'Agreement Tag'
    _order = 'name'

    name = fields.Char(required=True, translate=True)
    color = fields.Integer(default=lambda self: randint(1, 11))

    _name_uniq = models.Constraint('UNIQUE(name)', 'This tag already exists.')
