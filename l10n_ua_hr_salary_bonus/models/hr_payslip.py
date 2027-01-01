from odoo import models, api


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    def _generate_accruals(self):
        """Extend accrual generation to include bonuses.

        The bonus lines are auto-generated: the computation removes them and
        makes them again. A bonus whose line this payslip had is made again
        here, since the bonus stays linked to the payslip meanwhile.
        """
        recomputed = {payslip.id: payslip._bonuses_with_lines() for payslip in self}
        super()._generate_accruals()

        for payslip in self:
            payslip._generate_bonus_accruals(recomputed[payslip.id])

    def _bonuses_with_lines(self):
        """The bonuses this payslip has auto-generated lines for."""
        self.ensure_one()
        return self.env['hr.bonus'].browse([
            line.source_ref.id for line in self.accrual_ids
            if line.is_auto_generated and line.source_ref
            and line.source_ref._name == 'hr.bonus'
        ])

    def _generate_bonus_accruals(self, recomputed=None):
        """Generate accrual lines for confirmed bonuses.

        Each line takes the accrual type of the bonus type, which sets its
        taxes, and refers to the bonus it pays. `recomputed` are the bonuses
        whose lines this payslip had before the computation.
        """
        self.ensure_one()

        # Check if employee has bonus system enabled
        if not self.employee_id.bonus_system_enabled:
            return

        recomputed = recomputed or self.env['hr.bonus']
        # Find confirmed bonuses for this period: those in no payslip yet and
        # those this payslip had lines for
        bonuses = self.env['hr.bonus'].search([
            ('employee_id', '=', self.employee_id.id),
            ('state', '=', 'confirmed'),
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
            '|', ('payslip_id', '=', False),
            '&', ('payslip_id', '=', self.id), ('id', 'in', recomputed.ids),
        ])

        for bonus in bonuses:
            self.env['hr.payslip.accrual'].create({
                'payslip_id': self.id,
                'accrual_type_id': bonus.bonus_type_id.accrual_type_id.id,
                'quantity': 1,
                'rate': bonus.amount,
                'amount': bonus.amount,
                'notes': f"{bonus.bonus_type_id.name}: {bonus.name}",
                'source_ref': f'hr.bonus,{bonus.id}',
                'is_auto_generated': True,
            })

            # Link bonus to payslip
            bonus.payslip_id = self.id

    def action_payslip_done(self):
        """Override to mark linked bonuses as paid."""
        res = super().action_payslip_done()

        # Mark linked bonuses as paid
        bonuses = self.env['hr.bonus'].search([
            ('payslip_id', 'in', self.ids),
            ('state', '=', 'confirmed'),
        ])
        if bonuses:
            bonuses.write({'state': 'paid'})

        return res

    def action_payslip_cancel(self):
        """Override to unlink bonuses when payslip is cancelled."""
        # Get linked bonuses before cancelling
        bonuses = self.env['hr.bonus'].search([
            ('payslip_id', 'in', self.ids),
        ])

        res = super().action_payslip_cancel()

        # Reset bonuses to confirmed state and unlink from payslip
        if bonuses:
            bonuses.write({
                'state': 'confirmed',
                'payslip_id': False,
            })

        return res
