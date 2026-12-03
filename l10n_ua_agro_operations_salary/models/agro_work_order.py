from odoo import fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_compare


class HrPieceWorkEntry(models.Model):
    _inherit = 'hr.piece.work.entry'

    l10n_ua_agro_worker_id = fields.Many2one(
        'l10n_ua.agro.work.order.worker', string='Field Work Order Line',
        index='btree_not_null', ondelete='set null', readonly=True)


class AgroWorkOrder(models.Model):
    _inherit = 'l10n_ua.agro.work.order'

    def action_done(self):
        drafts = self.filtered(lambda o: o.state == 'draft')
        drafts._check_piece_rates()
        res = super().action_done()
        drafts.filtered(lambda o: o.state == 'done')._create_piece_work_entries()
        return res

    def _check_piece_rates(self):
        """Piece-work entries are written with sudo(): a field user may pay only the
        catalogue rate of the operation; another rate needs the HR officer rights."""
        if self.env.su or self.env.user.has_group('l10n_ua_hr_base.group_hr_ua_officer'):
            return
        precision = self.env['decimal.precision'].precision_get('Product Price')
        for order in self:
            catalogue = order.operation_type_id.piece_rate
            for worker in order.worker_ids.filtered('amount'):
                if float_compare(worker.rate, catalogue, precision_digits=precision):
                    # a field user reads hr.employee.public only: the name comes through sudo()
                    raise AccessError(self.env._(
                        'The piece rate %(rate)s of %(employee)s in %(order)s differs from the '
                        'rate %(catalogue)s of the operation "%(operation)s". Only an HR officer '
                        'can validate a work order with a custom piece rate. If the rate of the '
                        'operation has changed since the line was created, set the line rate to '
                        '%(catalogue)s.',
                        rate=worker.rate, employee=worker.employee_id.sudo().name, order=order.name,
                        catalogue=catalogue, operation=order.operation_type_id.name))

    def _create_piece_work_entries(self):
        entries = []
        for order in self:
            for worker in order.worker_ids.filtered('amount'):
                entries.append({
                    'name': '%s: %s, %s' % (order.name, order.operation_type_id.name,
                                            order.field_id.display_name),
                    'employee_id': worker.employee_id.id,
                    'date': order.date,
                    'quantity': worker.volume,
                    'unit_rate': worker.rate,
                    'company_id': order.company_id.id,
                    'l10n_ua_agro_worker_id': worker.id,
                })
        self.env['hr.piece.work.entry'].sudo().create(entries)

    def action_cancel(self):
        entries = self.env['hr.piece.work.entry'].sudo().search([
            ('l10n_ua_agro_worker_id.order_id', 'in', self.ids)])
        for entry in entries:
            payslip = self.env['hr.payslip'].sudo().search([
                ('employee_id', '=', entry.employee_id.id),
                ('date_from', '<=', entry.date),
                ('date_to', '>=', entry.date),
                ('state', '=', 'done'),
            ], limit=1)
            if payslip:
                raise UserError(self.env._(
                    'The pay of %(employee)s for %(date)s is already in the validated payslip '
                    '%(payslip)s: cancel the payslip first.',
                    employee=entry.employee_id.name, date=entry.date, payslip=payslip.display_name))
        entries.unlink()
        return super().action_cancel()
