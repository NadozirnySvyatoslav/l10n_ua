from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    l10n_ua_delivery_cost_per_t = fields.Float(
        string='Доставка нашим транспортом, грн/т', digits='Product Price',
        help='Собівартість власної доставки цьому клієнту — пряма витрата на клієнта.')
