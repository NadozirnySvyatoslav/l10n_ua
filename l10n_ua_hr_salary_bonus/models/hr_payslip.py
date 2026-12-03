from odoo import models

# Context key: the payslip a temporary copy is computed for (recomputation of
# a closed period), whose bonuses the copy includes without taking them.
BONUS_SOURCE_PAYSLIP = 'l10n_ua_bonus_source_payslip_id'


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    def _generate_accruals(self):
        """Extend accrual generation to include bonuses."""
        super()._generate_accruals()

        for payslip in self:
            payslip._generate_bonus_accruals()

    def _generate_bonus_accruals(self):
        """Lines of the bonuses of the payslip, one per bonus.

        The lines are auto-generated: the computation removes them and builds
        them again, so a bonus never gives two lines and a removed line comes
        back while the bonus is confirmed. A bonus is in the payslip when it
        is confirmed, dated in the period of the payslip, and in no other
        payslip.
        """
        self.ensure_one()
        source_id = self.env.context.get(BONUS_SOURCE_PAYSLIP)
        own_ids = [self.id] + ([source_id] if source_id else [])
        Bonus = self.env['hr.bonus']
        bonuses = Bonus
        if self.employee_id.bonus_system_enabled:
            bonuses = Bonus.search([
                ('employee_id', '=', self.employee_id.id),
                ('date', '>=', self.date_from),
                ('date', '<=', self.date_to),
                '|',
                '&', ('payslip_id', '=', False), ('state', '=', 'confirmed'),
                '&', ('payslip_id', 'in', own_ids), ('state', 'in', ('confirmed', 'paid')),
            ])
        default_type = self.env['hr.accrual.type'].search([('code', '=', 'BONUS')], limit=1)
        bonuses = bonuses.filtered(lambda bonus: bonus.accrual_type_id or default_type)
        if not source_id:
            # Bonuses that no longer belong to the payslip leave it.
            (Bonus.search([('payslip_id', '=', self.id)]) - bonuses).write({'payslip_id': False})
        if not bonuses:
            return
        self.env['hr.payslip.accrual'].create([{
            'payslip_id': self.id,
            'bonus_id': bonus.id,
            'accrual_type_id': (bonus.accrual_type_id or default_type).id,
            'quantity': 1,
            'rate': bonus.amount,
            'amount': bonus.amount,
            'l10n_ua_bonus_period_to': bonus.period_to and bonus.period_to.replace(day=1),
            'is_auto_generated': True,
            'notes': '%s: %s' % (bonus.bonus_type_id.name, bonus.name),
        } for bonus in bonuses])
        if not source_id:
            bonuses.filtered(lambda bonus: bonus.payslip_id != self).write({'payslip_id': self.id})

    def _recompute_period_gross(self):
        """The temporary copy of the payslip includes its bonuses."""
        self.ensure_one()
        return super(HrPayslip, self.with_context(**{BONUS_SOURCE_PAYSLIP: self.id}))._recompute_period_gross()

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
