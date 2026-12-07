from odoo import api, fields, models


class MarketPrice(models.Model):
    _name = 'l10n_ua.market.price'
    _description = 'Ринкова ціна сировини'
    _order = 'date desc, id desc'
    _check_company_auto = True

    product_id = fields.Many2one('product.product', string='Товар', required=True, index=True)
    date = fields.Date(string='Дата', required=True, default=fields.Date.context_today)
    price = fields.Monetary(string='Ціна за од.', required=True)
    uom_id = fields.Many2one(related='product_id.uom_id', string='Од.')
    source = fields.Char(string='Джерело', help='Біржа, котирування трейдерів, договір.')
    company_id = fields.Many2one(
        'res.company', string='Компанія', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')

    @api.model
    def _get_price(self, product, date=None, company=None):
        """Latest market price on or before the date, 0.0 if none."""
        company = company or self.env.company
        record = self.search([
            ('product_id', '=', product.id),
            ('company_id', '=', company.id),
            ('date', '<=', date or fields.Date.context_today(self)),
        ], limit=1)
        return record.price
