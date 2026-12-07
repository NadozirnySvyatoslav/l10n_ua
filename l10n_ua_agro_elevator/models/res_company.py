from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    l10n_ua_elevator_base_moisture = fields.Float(
        string='Базисна вологість, %', digits=(5, 2), default=14.0,
        help='Вологість, до якої сушать зерно; від неї рахують усушку.')
    l10n_ua_elevator_base_impurity = fields.Float(
        string='Базисна смітна домішка, %', digits=(5, 2), default=1.0)
    l10n_ua_elevator_waste_product_id = fields.Many2one(
        'product.product', string='Відходи очищення',
        help='Товар, яким оприбутковуються зворотні відходи очищення.')
    l10n_ua_elevator_location_id = fields.Many2one(
        'stock.location', string='Локація елеватора',
        domain="[('usage', '=', 'internal'), ('company_id', 'in', [id, False])]",
        help='Батьківська локація силосів; на її залишки нараховується зберігання.')
    l10n_ua_elevator_processing_location_id = fields.Many2one(
        'stock.location', string='Локація доробки',
        help='Віртуальна локація, через яку проходить зерно під час очищення і сушіння. '
             'Створюється автоматично.')

    def _l10n_ua_elevator_processing_location(self):
        """Virtual location the grain passes through while it is cleaned and
        dried. Not valued, so the move out of the bin takes the value of the
        batch and the move back brings the new value."""
        self.ensure_one()
        location = self.l10n_ua_elevator_processing_location_id
        if location:
            return location
        parent = self.env.ref('stock.stock_location_locations_virtual', raise_if_not_found=False)
        location = self.env['stock.location'].sudo().create({
            'name': 'Доробка зерна',
            'usage': 'production',
            'location_id': parent.id if parent else False,
            'company_id': self.id,
        })
        self.sudo().l10n_ua_elevator_processing_location_id = location
        return location
