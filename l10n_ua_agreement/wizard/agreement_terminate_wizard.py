from odoo import fields, models


class L10nUaAgreementTerminateWizard(models.TransientModel):
    _name = 'l10n_ua.agreement.terminate.wizard'
    _description = 'Terminate Agreement'

    agreement_id = fields.Many2one('l10n_ua.agreement', required=True, ondelete='cascade')
    date = fields.Date(string='Termination Date', required=True,
                       default=fields.Date.context_today)
    reason_id = fields.Many2one(
        'l10n_ua.agreement.termination.reason', string='Reason', required=True)
    note = fields.Text(string='Details')

    def action_confirm(self):
        self.ensure_one()
        self.agreement_id._terminate(self.date, self.reason_id, self.note)
        return {'type': 'ir.actions.act_window_close'}
