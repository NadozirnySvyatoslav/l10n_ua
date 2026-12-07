from odoo import fields, models


class ProductProduct(models.Model):
    _inherit = 'product.product'

    def _l10n_ua_cost_types(self, date=None):
        """All the costs a price decision can rest on, per 1 unit."""
        self.ensure_one()
        date = date or fields.Date.context_today(self)
        Plan = self.env['l10n_ua.cost.plan']
        MarketPrice = self.env['l10n_ua.market.price']
        plan = Plan._find_plan(self, date, self.env.company) or self.l10n_ua_cost_plan_id
        last_closing = self.env['l10n_ua.cost.closing.line'].search([
            ('product_id', '=', self.id), ('state', '=', 'posted'),
            ('company_id', '=', self.env.company.id),
        ], order='date_to desc', limit=1)
        result = {
            'historical': last_closing.actual_unit,
            'current': self._l10n_ua_current_cost() if self.qty_available > 0 else 0.0,
            'planned': self.l10n_ua_planned_cost,
            'expected': 0.0,
            'replacement': 0.0,
            'material_market': 0.0,
            'plan': plan,
        }
        if plan:
            line = plan._line_for(self)
            if line:
                components = [c for c, _q in plan._bom_components(line)]
                current = {c: c._l10n_ua_current_cost() for c in components}
                market = {c: MarketPrice._get_price(c, date, plan.company_id) or current[c] for c in components}
                result['expected'] = plan._compute_costs(prices=current)[line]['total']
                result['replacement'] = plan._compute_costs(prices=market)[line]['total']
            if plan.main_material_id:
                result['material_market'] = MarketPrice._get_price(plan.main_material_id, date, plan.company_id)
        for key in ('current', 'historical', 'expected', 'replacement'):
            if not result[key]:
                result[key] = result['planned']
        return result

    def _l10n_ua_basis_cost(self, group, date=None):
        self.ensure_one()
        basis = group.cost_basis or 'replacement'
        return self._l10n_ua_cost_types(date)[basis]

    def _l10n_ua_sale_price(self, group=None):
        self.ensure_one()
        if group is None:
            group = self.env['l10n_ua.customer.group'].search([('is_holding', '=', False)], limit=1)
        if group and group.pricelist_id:
            return group.pricelist_id._get_product_price(self, 1.0)
        return super()._l10n_ua_sale_price(group)
