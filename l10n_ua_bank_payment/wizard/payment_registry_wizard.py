from odoo import api, fields, models


class L10nUaBankPaymentRegistryWizard(models.TransientModel):
    """Реєстр платежів із вибраних рахунків постачальників."""
    _name = 'l10n_ua.bank.payment.registry.wizard'
    _description = 'Create Payment Registry'

    company_id = fields.Many2one('res.company', required=True,
                                 default=lambda self: self.env.company)
    move_ids = fields.Many2many('account.move', string='Рахунки', required=True)
    journal_id = fields.Many2one(
        'account.journal', string='Банківський журнал', required=True,
        domain="[('type', '=', 'bank'), ('company_id', '=', company_id)]",
        default=lambda self: self.env['account.journal'].search([
            ('type', '=', 'bank'), ('company_id', '=', self.env.company.id),
            ('bank_account_id', '!=', False)], limit=1))
    payment_date = fields.Date(string='Дата платежу', required=True,
                               default=fields.Date.context_today)
    total_amount = fields.Monetary(compute='_compute_total', currency_field='currency_id',
                                   string='Сума до оплати')
    currency_id = fields.Many2one(related='company_id.currency_id')

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        ctx = self.env.context
        if 'move_ids' in fields_list and ctx.get('active_model') == 'account.move':
            res['move_ids'] = [fields.Command.set(ctx.get('active_ids') or [])]
        return res

    @api.depends('move_ids')
    def _compute_total(self):
        for wizard in self:
            wizard.total_amount = sum(wizard.move_ids.filtered(
                lambda m: m.move_type in ('in_invoice', 'in_receipt') and m.state == 'posted'
            ).mapped('amount_residual'))

    def action_create(self):
        self.ensure_one()
        registry = self.env['l10n_ua.bank.payment']._create_from_moves(
            self.move_ids, self.journal_id, self.payment_date)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'l10n_ua.bank.payment',
            'res_id': registry.id,
            'view_mode': 'form',
        }
