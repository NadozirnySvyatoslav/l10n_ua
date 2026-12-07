from odoo import fields, models

from odoo.addons.l10n_ua_feedmill.models.cost_scenario import MARGIN_BASES

COST_BASES = [
    ('historical', 'Історична фактична'),
    ('current', 'Поточна (залишок на складі)'),
    ('expected', 'Очікувана'),
    ('planned', 'Планова виробнича'),
    ('replacement', 'Вартість заміщення сировини'),
]


class CustomerGroup(models.Model):
    _inherit = 'l10n_ua.customer.group'

    target_margin = fields.Float(string='Цільова маржа, %', digits=(5, 2))
    margin_base = fields.Selection(MARGIN_BASES, string='База маржі', default='price')
    cost_basis = fields.Selection(
        COST_BASES, string='Собівартість для ціни', default='replacement',
        help='Від якої собівартості рахується рекомендована ціна і маржа в замовленні.')
    pricelist_id = fields.Many2one('product.pricelist', string='Прайс-лист групи')
    financing_rate = fields.Float(
        string='Вартість грошей, % річних', digits=(5, 2), default=16.0,
        help='Для розрахунку вартості відстрочки платежу у прибутковості клієнта.')
