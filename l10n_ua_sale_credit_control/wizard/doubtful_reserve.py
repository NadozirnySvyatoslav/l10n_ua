from odoo import api, fields, models
from odoo.exceptions import UserError


class DoubtfulReserve(models.TransientModel):
    """Allowance for doubtful debts by ageing (НП(С)БО 10): a percentage of
    the overdue receivables of each term; related parties (holding) are
    excluded. Posts Dt expense / Ct allowance for the difference with the
    current balance of the allowance account."""
    _name = 'l10n_ua.doubtful.reserve'
    _description = 'Резерв сумнівних боргів'

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date = fields.Date(string='Дата', required=True, default=fields.Date.context_today)
    pct_1_30 = fields.Float(string='1–30 днів, %', default=0.0)
    pct_31_60 = fields.Float(string='31–60 днів, %', default=10.0)
    pct_over_60 = fields.Float(string='Понад 60 днів, %', default=50.0)
    journal_id = fields.Many2one(
        'account.journal', string='Журнал', domain="[('type', '=', 'general'), ('company_id', '=', company_id)]",
        default=lambda self: self._default_journal())
    expense_account_id = fields.Many2one(
        'account.account', string='Рахунок витрат (944)', default=lambda self: self._default_account('944'))
    reserve_account_id = fields.Many2one(
        'account.account', string='Рахунок резерву (38)', default=lambda self: self._default_account('38'))
    line_ids = fields.One2many('l10n_ua.doubtful.reserve.line', 'wizard_id', string='Клієнти')
    amount_total = fields.Monetary(string='Резерв', compute='_compute_amount_total')
    reserve_balance = fields.Monetary(string='Залишок резерву', compute='_compute_amount_total')
    amount_post = fields.Monetary(string='Донарахувати', compute='_compute_amount_total')

    @api.model
    def _default_journal(self):
        return self.env['account.journal'].search([
            *self.env['account.journal']._check_company_domain(self.env.company),
            ('type', '=', 'general'),
        ], limit=1)

    @api.model
    def _default_account(self, prefix):
        """First active account of the plan whose code starts with prefix
        (944 — doubtful debts expense, 38 — allowance for doubtful debts)."""
        return self.env['account.account'].search([
            *self.env['account.account']._check_company_domain(self.env.company),
            ('code', '=like', prefix + '%'),
            ('active', '=', True),
        ], order='code', limit=1)

    @api.depends('line_ids.amount', 'reserve_account_id', 'date')
    def _compute_amount_total(self):
        for wiz in self:
            wiz.amount_total = sum(wiz.line_ids.mapped('amount'))
            balance = 0.0
            if wiz.reserve_account_id:
                groups = self.env['account.move.line']._read_group([
                    ('account_id', '=', wiz.reserve_account_id.id),
                    ('parent_state', '=', 'posted'),
                    ('date', '<=', wiz.date),
                ], aggregates=['balance:sum'])
                balance = -(groups[0][0] or 0.0) if groups else 0.0
            wiz.reserve_balance = balance
            wiz.amount_post = wiz.amount_total - balance

    def action_compute(self):
        self.ensure_one()
        self.line_ids.unlink()
        groups = self.env['l10n_ua.receivable.aging']._read_group(
            [('company_id', '=', self.company_id.id), ('is_holding', '=', False), ('amount_residual', '>', 0)],
            groupby=['partner_id'],
            aggregates=['amount_1_30:sum', 'amount_31_60:sum', 'amount_over_60:sum'])
        vals = []
        for partner, a1, a2, a3 in groups:
            amount = a1 * self.pct_1_30 / 100 + a2 * self.pct_31_60 / 100 + a3 * self.pct_over_60 / 100
            if self.currency_id.is_zero(amount):
                continue
            vals.append({
                'wizard_id': self.id, 'partner_id': partner.id,
                'amount_1_30': a1, 'amount_31_60': a2, 'amount_over_60': a3,
                'amount': self.currency_id.round(amount),
            })
        self.env['l10n_ua.doubtful.reserve.line'].create(vals)
        return self._reopen()

    def action_post(self):
        self.ensure_one()
        if not (self.journal_id and self.expense_account_id and self.reserve_account_id):
            raise UserError(self.env._('Вкажіть журнал, рахунок витрат і рахунок резерву.'))
        amount = self.currency_id.round(self.amount_post)
        if self.currency_id.is_zero(amount):
            raise UserError(self.env._('Резерв уже відповідає заборгованості.'))
        move = self.env['account.move'].create({
            'journal_id': self.journal_id.id,
            'date': self.date,
            'ref': self.env._('Резерв сумнівних боргів'),
            'line_ids': [
                (0, 0, {'account_id': self.expense_account_id.id, 'name': self.env._('Резерв сумнівних боргів'),
                        'debit': max(amount, 0), 'credit': max(-amount, 0)}),
                (0, 0, {'account_id': self.reserve_account_id.id, 'name': self.env._('Резерв сумнівних боргів'),
                        'debit': max(-amount, 0), 'credit': max(amount, 0)}),
            ],
        })
        move.action_post()
        return {'type': 'ir.actions.act_window', 'res_model': 'account.move', 'res_id': move.id, 'view_mode': 'form'}

    def _reopen(self):
        return {'type': 'ir.actions.act_window', 'name': self._description, 'res_model': self._name,
                'res_id': self.id, 'view_mode': 'form', 'target': 'new'}


class DoubtfulReserveLine(models.TransientModel):
    _name = 'l10n_ua.doubtful.reserve.line'
    _description = 'Резерв сумнівних боргів: клієнт'

    wizard_id = fields.Many2one('l10n_ua.doubtful.reserve', required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='wizard_id.currency_id')
    partner_id = fields.Many2one('res.partner', string='Клієнт')
    amount_1_30 = fields.Monetary(string='1–30')
    amount_31_60 = fields.Monetary(string='31–60')
    amount_over_60 = fields.Monetary(string='Понад 60')
    amount = fields.Monetary(string='Резерв')
