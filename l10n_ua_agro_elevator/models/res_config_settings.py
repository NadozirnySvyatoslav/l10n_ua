from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    l10n_ua_elevator_base_moisture = fields.Float(
        related='company_id.l10n_ua_elevator_base_moisture', readonly=False)
    l10n_ua_elevator_base_impurity = fields.Float(
        related='company_id.l10n_ua_elevator_base_impurity', readonly=False)
    l10n_ua_elevator_waste_product_id = fields.Many2one(
        related='company_id.l10n_ua_elevator_waste_product_id', readonly=False)
    l10n_ua_elevator_location_id = fields.Many2one(
        related='company_id.l10n_ua_elevator_location_id', readonly=False)
