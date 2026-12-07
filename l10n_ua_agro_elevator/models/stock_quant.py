from odoo import api, models
from odoo.fields import Domain


class StockQuant(models.Model):
    _inherit = 'stock.quant'

    @api.model
    def _get_removal_strategy_order(self, removal_strategy):
        if removal_strategy == 'proportional':
            return 'in_date ASC, id'
        return super()._get_removal_strategy_order(removal_strategy)

    def _get_gather_domain(self, product_id, location_id, lot_id=None, package_id=None, owner_id=None, strict=False):
        domain = super()._get_gather_domain(
            product_id, location_id, lot_id=lot_id, package_id=package_id, owner_id=owner_id, strict=strict)
        if self.env.context.get('l10n_ua_quality_filter'):
            domain = Domain.AND([domain, Domain('lot_id', '=', False) | Domain('lot_id.l10n_ua_quality_state', '=', 'approved')])
        return domain

    def _get_reserve_quantity(self, product_id, location_id, quantity, uom_id=None, lot_id=None,
                              package_id=None, owner_id=None, strict=False):
        """Never reserve lots that the laboratory has not approved; in a
        location with the "proportional" removal strategy (mixed silo) spread
        the reservation over all lots in proportion to their free quantity."""
        if product_id.uom_id.compare(quantity, 0) <= 0:
            return super()._get_reserve_quantity(
                product_id, location_id, quantity, uom_id=uom_id, lot_id=lot_id,
                package_id=package_id, owner_id=owner_id, strict=strict)
        self = self.with_context(l10n_ua_quality_filter=True)
        if not lot_id and not package_id and not strict \
                and product_id.tracking == 'lot' \
                and self._get_removal_strategy(product_id, location_id) == 'proportional':
            return self._l10n_ua_proportional_reserve(product_id, location_id, quantity, owner_id=owner_id)
        return super(StockQuant, self)._get_reserve_quantity(
            product_id, location_id, quantity, uom_id=uom_id, lot_id=lot_id,
            package_id=package_id, owner_id=owner_id, strict=strict)

    def _l10n_ua_proportional_reserve(self, product_id, location_id, quantity, owner_id=None):
        self = self.sudo()
        uom = product_id.uom_id
        quants = self._gather(product_id, location_id, owner_id=owner_id, qty=quantity)
        free = [(q, q.quantity - q.reserved_quantity) for q in quants]
        free = [(q, f) for q, f in free if uom.compare(f, 0) > 0]
        total_free = sum(f for _q, f in free)
        if uom.compare(total_free, 0) <= 0:
            return []
        quantity = min(quantity, total_free)
        result = []
        distributed = 0.0
        for quant, qty in free:
            share = uom.round(qty * quantity / total_free, rounding_method='DOWN')
            share = min(share, qty)
            result.append([quant, share])
            distributed += share
        # Rounding remainder: give it to the lots that still have room, largest first.
        remainder = uom.round(quantity - distributed)
        for item in sorted(result, key=lambda r: -(r[0].quantity - r[0].reserved_quantity - r[1])):
            if uom.compare(remainder, 0) <= 0:
                break
            room = item[0].quantity - item[0].reserved_quantity - item[1]
            add = min(room, remainder)
            item[1] += add
            remainder = uom.round(remainder - add)
        return [(q, qty) for q, qty in result if uom.compare(qty, 0) > 0]
