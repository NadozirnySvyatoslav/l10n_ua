from odoo import api, fields, models


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    l10n_ua_vehicle = fields.Char(string='Автомобіль')
    l10n_ua_driver = fields.Char(string='Водій')
    l10n_ua_gross_weight = fields.Float(string='Брутто, т', digits=(16, 3))
    l10n_ua_tare_weight = fields.Float(string='Тара, т', digits=(16, 3))
    l10n_ua_net_weight = fields.Float(
        string='Нетто, т', digits=(16, 3), compute='_compute_l10n_ua_net_weight', store=True)

    @api.depends('l10n_ua_gross_weight', 'l10n_ua_tare_weight')
    def _compute_l10n_ua_net_weight(self):
        for picking in self:
            picking.l10n_ua_net_weight = max(0.0, picking.l10n_ua_gross_weight - picking.l10n_ua_tare_weight)
