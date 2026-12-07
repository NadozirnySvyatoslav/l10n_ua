from odoo import models


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    def _action_done(self):
        """A batch the laboratory has not approved may not leave the
        warehouse to a customer nor go into production."""
        if not self.env.context.get('l10n_ua_skip_quality_check'):
            lines = self.filtered(
                lambda ml: ml.lot_id
                and ml.location_id.usage == 'internal'
                and ml.location_dest_id.usage in ('customer', 'production')
                and not ml.is_inventory
                and ml.product_uom_id.compare(ml.quantity, 0) > 0)
            lines.lot_id._l10n_ua_check_quality()
        return super()._action_done()
