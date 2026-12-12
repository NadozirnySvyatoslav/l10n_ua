from odoo import api, fields, models

from odoo.addons.l10n_ua_feedmill.models.cost_scenario import margin_pct


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    l10n_ua_own_delivery = fields.Boolean(
        string='Доставка нашим транспортом', compute='_compute_l10n_ua_own_delivery', store=True, readonly=False)
    l10n_ua_target_margin = fields.Float(
        related='l10n_ua_customer_group_id.target_margin', string='Цільова маржа, %')
    l10n_ua_margin_warning = fields.Char(string='Маржа нижча за цільову', compute='_compute_l10n_ua_margin_warning')

    @api.depends('partner_id')
    def _compute_l10n_ua_own_delivery(self):
        for order in self:
            order.l10n_ua_own_delivery = bool(order.partner_id.commercial_partner_id.l10n_ua_delivery_cost_per_t)

    @api.depends('order_line.l10n_ua_below_target')
    def _compute_l10n_ua_margin_warning(self):
        for order in self:
            lines = order.order_line.filtered('l10n_ua_below_target')
            order.l10n_ua_margin_warning = self.env._(
                'Ціна не забезпечує цільову маржу %(target)s%% для: %(products)s',
                target=order.l10n_ua_target_margin,
                products=', '.join(lines.product_id.mapped('display_name'))) if lines else False


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    l10n_ua_basis_cost = fields.Float(
        string='Собівартість для маржі', digits='Product Price', compute='_compute_l10n_ua_margin')
    l10n_ua_margin_pct = fields.Float(string='Маржа, %', digits=(5, 2), compute='_compute_l10n_ua_margin')
    l10n_ua_below_target = fields.Boolean(string='Нижче цільової', compute='_compute_l10n_ua_margin')

    @api.depends('product_id', 'price_unit', 'discount', 'order_id.partner_id')
    def _compute_l10n_ua_margin(self):
        for line in self:
            group = line.order_id.l10n_ua_customer_group_id
            if not line.product_id or not group or not line.product_id.l10n_ua_cost_plan_id:
                line.l10n_ua_basis_cost = line.l10n_ua_margin_pct = 0.0
                line.l10n_ua_below_target = False
                continue
            cost = line.product_id._l10n_ua_basis_cost(group, line.order_id.date_order and line.order_id.date_order.date())
            price = line.price_unit * (1 - (line.discount or 0.0) / 100.0)
            pct = margin_pct(price, cost, group.margin_base or 'price')
            line.l10n_ua_basis_cost = cost
            line.l10n_ua_margin_pct = pct
            line.l10n_ua_below_target = bool(group.target_margin) and pct < group.target_margin - 0.005

    @api.depends('order_id.partner_id', 'order_id.date_order')
    def _compute_purchase_price(self):
        """The cost of the standard margin (sale_margin) is the one the customer
        group prices from, so the order shows one margin, not two."""
        super()._compute_purchase_price()
        for line in self:
            group = line.order_id.l10n_ua_customer_group_id
            if line.product_id and group and line.product_id.l10n_ua_cost_plan_id:
                cost = line.product_id._l10n_ua_basis_cost(
                    group, line.order_id.date_order and line.order_id.date_order.date())
                line.purchase_price = line.product_id.uom_id._compute_price(cost, line.product_uom_id)
