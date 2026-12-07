from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    l10n_ua_cost_plan_id = fields.Many2one(
        'l10n_ua.cost.plan', string='План собівартості', copy=False,
        help='Затверджений план, з якого взято планову собівартість.')
    l10n_ua_planned_material_cost = fields.Float(
        string='Сировина (план), грн/т', digits='Product Price', copy=False)
    l10n_ua_planned_elevator_cost = fields.Float(
        string='Витрати елеватора (план), грн/т', digits='Product Price', copy=False)
    l10n_ua_planned_conversion_cost = fields.Float(
        string='Переробка (план), грн/т', digits='Product Price', copy=False)
    l10n_ua_planned_cost = fields.Float(
        string='Планова собівартість, грн/т', digits='Product Price', copy=False,
        help='Сировина за плановими цінами + витрати елеватора + переробка за плановими ставками.')


class ProductProduct(models.Model):
    _inherit = 'product.product'

    def _l10n_ua_current_cost(self, location=None):
        """Current cost of one unit: for a lot-valued product the weighted
        average of the batches in stock (optionally in one location, e.g. the
        mixed silo), otherwise the product cost."""
        self.ensure_one()
        if not self.lot_valuated:
            return self.standard_price
        domain = [('product_id', '=', self.id), ('quantity', '>', 0), ('lot_id', '!=', False)]
        if location:
            domain.append(('location_id', 'child_of', location.id))
        else:
            domain.append(('location_id.usage', '=', 'internal'))
        quants = self.env['stock.quant'].search(domain)
        qty = sum(quants.mapped('quantity'))
        if not qty:
            return self.standard_price
        value = sum(q.quantity * q.lot_id.l10n_ua_unit_cost for q in quants)
        return value / qty

    def _l10n_ua_sale_price(self, group=None):
        """Current selling price of 1 unit, used by scenarios and the
        sensitivity analysis. Pricing modules may refine it per customer group."""
        self.ensure_one()
        return self.list_price
