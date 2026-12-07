from odoo import models


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def _l10n_ua_delivery_amount(self):
        """Value of the goods being shipped at the order prices (with taxes)."""
        self.ensure_one()
        amount = 0.0
        for move in self.move_ids.filtered(lambda m: m.sale_line_id and m.state != 'cancel'):
            line = move.sale_line_id
            qty = move.quantity or move.product_uom_qty
            if line.product_uom_qty:
                amount += line.price_total * qty / line.product_uom_qty
        return amount

    def button_validate(self):
        if not self.env.context.get('l10n_ua_skip_credit_check'):
            for picking in self.filtered(lambda p: p.picking_type_code == 'outgoing' and p.sale_id):
                # Goods already in open orders are counted once: the order is
                # excluded and only this delivery is added to the exposure.
                picking.sale_id._l10n_ua_check_credit(
                    amount=picking._l10n_ua_delivery_amount(), at_delivery=True)
        return super().button_validate()
