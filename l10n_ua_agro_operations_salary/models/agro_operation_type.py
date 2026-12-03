from odoo import api, models
from odoo.exceptions import AccessError
from odoo.tools import float_compare


class AgroOperationType(models.Model):
    _inherit = 'l10n_ua.agro.operation.type'

    def _check_piece_rate_rights(self):
        """#774: the catalogue piece rate is the pay rate of work orders validated by
        field users, so only an HR officer may set or change it."""
        if self.env.su or self.env.user.has_group('l10n_ua_hr_base.group_hr_ua_officer'):
            return
        raise AccessError(self.env._(
            'Only an HR officer can set the piece rate of a field operation: '
            'it is the pay rate of the machine operators.'))

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get('piece_rate') for vals in vals_list):
            self._check_piece_rate_rights()
        return super().create(vals_list)

    def write(self, vals):
        if 'piece_rate' in vals:
            precision = self.env['decimal.precision'].precision_get('Product Price')
            if any(float_compare(rec.piece_rate, vals['piece_rate'] or 0.0, precision_digits=precision)
                   for rec in self):
                self._check_piece_rate_rights()
        return super().write(vals)
