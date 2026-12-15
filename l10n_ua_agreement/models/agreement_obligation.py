from datetime import timedelta

from odoo import api, fields, models


class L10nUaAgreementObligation(models.Model):
    """Зобов'язання за договором: оплата, поставка, етап робіт, звіт тощо.

    Графік зобов'язань — основа контролю виконання договору: прострочені
    зобов'язання видно у списку, відповідальний отримує нагадування.
    """
    _name = 'l10n_ua.agreement.obligation'
    _description = 'Agreement Obligation'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_due, id'

    agreement_id = fields.Many2one(
        'l10n_ua.agreement', string='Agreement', required=True,
        ondelete='cascade', index=True)
    name = fields.Char(string='Obligation', required=True, tracking=True)
    obligation_type = fields.Selection(
        [
            ('payment', 'Payment'),
            ('delivery', 'Delivery'),
            ('service', 'Services / Works'),
            ('document', 'Documents'),
            ('other', 'Other'),
        ],
        string='Type', required=True, default='payment',
    )
    party = fields.Selection(
        [('us', 'Our Company'), ('partner', 'Partner')],
        string='Obliged Party', required=True, default='partner',
        help='Who must perform the obligation.')
    date_due = fields.Date(string='Due Date', required=True, tracking=True)
    amount = fields.Monetary(currency_field='currency_id')
    currency_id = fields.Many2one(related='agreement_id.currency_id')
    partner_id = fields.Many2one(related='agreement_id.partner_id', store=True)
    company_id = fields.Many2one(related='agreement_id.company_id', store=True, index=True)
    user_id = fields.Many2one(
        'res.users', string='Responsible',
        default=lambda self: self.env.user)
    state = fields.Selection(
        [('open', 'Open'), ('done', 'Fulfilled'), ('cancelled', 'Cancelled')],
        string='Status', required=True, default='open', tracking=True,
    )
    date_done = fields.Date(string='Fulfilled on', tracking=True)
    is_overdue = fields.Boolean(
        string='Overdue', compute='_compute_is_overdue', search='_search_is_overdue')
    reminder_sent = fields.Boolean(copy=False)
    note = fields.Text()

    @api.depends('state', 'date_due')
    def _compute_is_overdue(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.is_overdue = rec.state == 'open' and bool(rec.date_due) and rec.date_due < today

    def _search_is_overdue(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            return NotImplemented
        today = fields.Date.context_today(self)
        overdue = [('state', '=', 'open'), ('date_due', '<', today)]
        if (operator == '=') == value:
            return overdue
        return ['|', ('state', '!=', 'open'), ('date_due', '>=', today)]

    def action_done(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.write({'state': 'done', 'date_done': rec.date_done or today})
        self.activity_feedback(['l10n_ua_agreement.mail_activity_agreement_obligation'])

    def action_reopen(self):
        self.write({'state': 'open', 'date_done': False})

    def action_cancel(self):
        self.write({'state': 'cancelled'})
        self.activity_unlink(['l10n_ua_agreement.mail_activity_agreement_obligation'])

    @api.model
    def _cron_remind(self):
        """Нагадування відповідальним за кілька днів до строку зобов'язання."""
        today = fields.Date.context_today(self)
        obligations = self.search([
            ('state', '=', 'open'),
            ('reminder_sent', '=', False),
            ('agreement_id.state', '=', 'signed'),
            ('date_due', '<=', today + timedelta(days=7)),
        ])
        for rec in obligations:
            user = rec.user_id or rec.agreement_id.user_id or self.env.user
            rec.activity_schedule(
                'l10n_ua_agreement.mail_activity_agreement_obligation',
                date_deadline=rec.date_due,
                summary=rec.with_context(lang=user.lang or self.env.lang).env._(
                    'Obligation due: %s', rec.name),
                user_id=user.id,
            )
        obligations.reminder_sent = True
