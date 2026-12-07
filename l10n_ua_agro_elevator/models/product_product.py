from odoo import models


class ProductProduct(models.Model):
    _inherit = 'product.product'

    def _change_standard_price(self, old_price):
        """Batches of a lot-valued product carry their own cost; a
        product-level price record would override the average cost of every
        batch moved before it (Odoo applies product-level `product.value`
        records to all lots). Keep the cost per batch only."""
        return super(ProductProduct, self.filtered(lambda p: not p.lot_valuated))._change_standard_price(old_price)
