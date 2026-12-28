from odoo import fields, models


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    l10n_ua_agreement_id = fields.Many2one(
        'l10n_ua.agreement',
        string='Agreement',
        ondelete='restrict',
        index=True,
        copy=False,
        help='The agreement the payment was made under, for settlements by '
             'agreement.',
    )

    def _generate_move_vals(self, *args, **kwargs):
        vals = super()._generate_move_vals(*args, **kwargs)
        if self.l10n_ua_agreement_id:
            vals['l10n_ua_agreement_id'] = self.l10n_ua_agreement_id.id
        return vals

    def write(self, vals):
        res = super().write(vals)
        if 'l10n_ua_agreement_id' in vals:
            # The journal items read the agreement from the entry. The payment
            # register posts the payment first and sets the agreement after.
            self.move_id.write({'l10n_ua_agreement_id': vals['l10n_ua_agreement_id']})
        return res


class AccountPaymentRegister(models.TransientModel):
    _inherit = 'account.payment.register'

    def _create_payments(self):
        """Проставити договір на платежі, якщо всі оплачувані рахунки — за одним."""
        payments = super()._create_payments()
        agreements = self.line_ids.mapped('move_id.l10n_ua_agreement_id')
        if len(agreements) == 1:
            payments.l10n_ua_agreement_id = agreements.id
        return payments
