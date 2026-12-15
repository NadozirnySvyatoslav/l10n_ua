from odoo import _, fields, models
from odoo.exceptions import UserError


class L10nUaAgreementApprovalWizard(models.TransientModel):
    _name = 'l10n_ua.agreement.approval.wizard'
    _description = 'Agreement Approval Decision'

    agreement_id = fields.Many2one('l10n_ua.agreement', required=True, ondelete='cascade')
    decision = fields.Selection(
        [('approve', 'Approve'), ('reject', 'Reject')], required=True, default='approve')
    comment = fields.Text()

    def action_confirm(self):
        self.ensure_one()
        if self.decision == 'reject':
            if not (self.comment or '').strip():
                raise UserError(_('Explain why the agreement is rejected.'))
            self.agreement_id.action_reject(self.comment)
        else:
            self.agreement_id.action_approve(self.comment)
        return {'type': 'ir.actions.act_window_close'}
