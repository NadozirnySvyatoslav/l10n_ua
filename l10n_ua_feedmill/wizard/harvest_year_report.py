from odoo import models


class HarvestYearReport(models.TransientModel):
    _inherit = 'l10n_ua.harvest.year.report'

    def _dashboard_values(self, end, consumption):
        """Add what the grain of different harvests did to the cost of feed."""
        values = super()._dashboard_values(end, consumption)
        values['feed_rows'] = []
        # The cost of feed is shown only to those who may see cost plans
        if not self.market_price or not all(
                self.env[model].has_access('read') for model in ('l10n_ua.cost.plan', 'mrp.production')):
            return values
        feed = {}
        for move_line, value in consumption:
            production = move_line.move_id.raw_material_production_id
            if not production:
                continue
            row = feed.setdefault(production.product_id, {
                'productions': self.env['mrp.production'], 'grain_qty': 0.0, 'grain_value': 0.0})
            row['productions'] |= production
            row['grain_qty'] += move_line.quantity_product_uom
            row['grain_value'] += value
        rows = []
        for product, row in feed.items():
            produced = sum(mo._l10n_ua_produced_qty() for mo in row['productions'])
            if not produced:
                continue
            unit_cost = sum(row['productions'].mapped('l10n_ua_finished_value')) / produced
            effect = (row['grain_qty'] * self.market_price - row['grain_value']) / produced
            rows.append({
                'name': product.display_name,
                'produced': produced,
                'grain_value': row['grain_value'] / produced,
                'grain_market': row['grain_qty'] * self.market_price / produced,
                'unit_cost': unit_cost,
                'unit_market': unit_cost + effect,
                'effect': effect,
            })
        values['feed_rows'] = rows
        return values
