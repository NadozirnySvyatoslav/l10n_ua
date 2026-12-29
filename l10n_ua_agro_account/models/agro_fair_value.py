from odoo import api, fields, models
from odoo.exceptions import ValidationError


class AgroFairValue(models.Model):
    """Справедлива вартість сільгосппродукції за вирахуванням очікуваних витрат
    на продаж (НП(С)БО 30, п. 9) — на дату, за одиницю виміру товару."""
    _name = 'l10n_ua.agro.fair.value'
    _description = 'Fair Value of Agricultural Produce'
    _order = 'date desc, product_id'

    product_id = fields.Many2one('product.product', string='Product', required=True, index=True)
    uom_id = fields.Many2one(related='product_id.uom_id')
    date = fields.Date(required=True, default=fields.Date.context_today)
    price = fields.Monetary(
        string='Market Price', required=True,
        help='Active market price per unit, with nothing deducted.')
    selling_cost = fields.Monetary(
        string='Costs to Sell', required=True, default=0.0,
        help='Expected costs directly attributable to the sale, per unit: commissions, duties, '
             'fees. Not the transport to the market, finance costs or income tax.')
    net_price = fields.Monetary(
        string='Fair Value less Costs to Sell', compute='_compute_net_price', store=True,
        help='The harvest is recognized at this price (P(S)BO 30, par. 9).')
    source = fields.Char(help='Джерело ціни: біржа, котирування трейдерів, договір.')
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')

    _product_date_uniq = models.Constraint(
        'UNIQUE(product_id, date, company_id)',
        'There is already a fair value of this product on this date.',
    )

    @api.depends('price', 'selling_cost')
    def _compute_net_price(self):
        for record in self:
            record.net_price = record.price - record.selling_cost

    @api.constrains('price', 'selling_cost')
    def _check_selling_cost(self):
        for record in self:
            if record.price <= 0:
                raise ValidationError(self.env._(
                    'The market price of %(product)s must be positive.',
                    product=record.product_id.display_name))
            if record.selling_cost < 0 or record.selling_cost >= record.price:
                raise ValidationError(self.env._(
                    'The costs to sell of %(product)s must be zero or more and less than the '
                    'market price.', product=record.product_id.display_name))

    @api.model
    def _get_price(self, product, on_date, company):
        """Fair value less costs to sell on the date, or None."""
        record = self.search([
            ('product_id', '=', product.id), ('date', '<=', on_date), ('company_id', '=', company.id),
        ], order='date desc', limit=1)
        return record.net_price if record else None
