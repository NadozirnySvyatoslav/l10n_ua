from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


class CreditRelease(models.Model):
    """Permission to confirm / ship an order of a blocked customer.

    Who asked, who decided, when, for what amount, why and until when —
    the decision stays with the order and the customer."""
    _name = 'l10n_ua.credit.release'
    _description = 'Дозвіл на відвантаження заблокованому клієнту'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char(string='Номер', default='/', copy=False, readonly=True)
    company_id = fields.Many2one(
        'res.company', string='Компанія', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    partner_id = fields.Many2one('res.partner', string='Клієнт', required=True, tracking=True)
    sale_order_id = fields.Many2one(
        'sale.order', string='Замовлення', tracking=True,
        domain="[('partner_id', 'child_of', partner_id)]")
    amount = fields.Monetary(string='Сума', tracking=True)
    reason = fields.Text(string='Обґрунтування', required=True, tracking=True)
    block_reason = fields.Text(string='Причина блокування', readonly=True)
    overdue_amount = fields.Monetary(string='Прострочено на момент запиту', readonly=True)
    overdue_days = fields.Integer(string='Днів прострочки', readonly=True)
    receivable = fields.Monetary(string='Дебіторка на момент запиту', readonly=True)
    credit_limit = fields.Monetary(string='Кредитний ліміт', readonly=True)
    valid_until = fields.Date(
        string='Діє до', tracking=True,
        default=lambda self: fields.Date.add(fields.Date.context_today(self), days=3))
    requested_by = fields.Many2one('res.users', string='Запросив', readonly=True, copy=False)
    requested_date = fields.Datetime(string='Дата запиту', readonly=True, copy=False)
    decided_by = fields.Many2one('res.users', string='Рішення ухвалив', readonly=True, copy=False, tracking=True)
    decided_date = fields.Datetime(string='Дата рішення', readonly=True, copy=False)
    decision_note = fields.Text(string='Коментар до рішення', tracking=True)
    state = fields.Selection(
        [('draft', 'Чернетка'), ('requested', 'Очікує рішення'),
         ('approved', 'Погоджено'), ('rejected', 'Відхилено')],
        string='Статус', default='draft', required=True, tracking=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('l10n_ua.credit.release') or '/'
        records = super().create(vals_list)
        records._snapshot()
        return records

    def _snapshot(self):
        for rec in self:
            partner = rec.partner_id.commercial_partner_id.sudo()
            reasons = rec.sale_order_id._l10n_ua_credit_reasons() if rec.sale_order_id else \
                partner._l10n_ua_credit_reasons(rec.amount)
            rec.write({
                'block_reason': '\n'.join(reasons),
                'overdue_amount': partner.l10n_ua_overdue_amount,
                'overdue_days': partner.l10n_ua_overdue_days,
                'receivable': partner.credit,
                'credit_limit': partner.credit_limit,
            })

    def _is_valid(self):
        self.ensure_one()
        return self.state == 'approved' and (
            not self.valid_until or self.valid_until >= fields.Date.context_today(self))

    def action_request(self):
        managers = self.env.ref('l10n_ua_sale_credit_control.group_credit_manager').user_ids
        for rec in self.filtered(lambda r: r.state == 'draft'):
            rec._snapshot()
            rec.write({
                'state': 'requested',
                'requested_by': self.env.user.id,
                'requested_date': fields.Datetime.now(),
            })
            for user in managers[:3]:
                rec.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=user.id,
                    summary=self.env._('Розблокувати відвантаження: %s', rec.partner_id.display_name),
                    note=rec.reason)
            if rec.sale_order_id:
                rec.sale_order_id.message_post(body=self.env._(
                    'Запит на розблокування %(name)s: %(reason)s', name=rec.name, reason=rec.reason))
        return True

    def _check_manager(self):
        if not self.env.user.has_group('l10n_ua_sale_credit_control.group_credit_manager'):
            raise AccessError(self.env._('Рішення щодо розблокування ухвалює фінансовий контролер.'))

    def _decide(self, state):
        self._check_manager()
        for rec in self:
            if rec.state not in ('draft', 'requested'):
                continue
            rec.write({
                'state': state,
                'decided_by': self.env.user.id,
                'decided_date': fields.Datetime.now(),
            })
            rec.activity_ids.action_done()
            label = dict(self._fields['state']._description_selection(self.env))[state]
            body = self.env._('%(name)s: %(state)s (%(user)s). %(note)s',
                              name=rec.name, state=label, user=self.env.user.name,
                              note=rec.decision_note or '')
            rec.sale_order_id.message_post(body=body)
            rec.partner_id.commercial_partner_id.message_post(body=body)

    def action_approve(self):
        self._decide('approved')

    def action_reject(self):
        self._decide('rejected')

    def unlink(self):
        if any(rec.state in ('approved', 'rejected') for rec in self):
            raise UserError(self.env._('Ухвалене рішення не можна видалити — воно є частиною журналу.'))
        return super().unlink()


class ResPartnerCredit(models.Model):
    _inherit = 'res.partner'

    def _l10n_ua_credit_reasons(self, amount=0.0, exclude_orders=None):
        """Why this customer may not get goods for the amount, [] if nothing."""
        self.ensure_one()
        partner = self.commercial_partner_id.sudo()
        if not partner.l10n_ua_credit_check:
            return []
        reasons = []
        currency = self.env.company.currency_id
        tolerance = partner._l10n_ua_tolerance_days()
        today = fields.Date.context_today(self)
        late = partner._l10n_ua_overdue_lines(today).filtered(
            lambda l: (today - l.date_maturity).days > tolerance)
        if late:
            days = max((today - l.date_maturity).days for l in late)
            reasons.append(self.env._(
                'Прострочена заборгованість %(amount)s, найдовша — %(days)s дн. (допустимо %(tolerance)s дн.)',
                amount=currency.format(sum(late.mapped('amount_residual'))), days=days, tolerance=tolerance))
        limit = partner.credit_limit
        if limit:
            orders = self.env['sale.order'].sudo().search([
                ('partner_id', 'child_of', partner.id), ('state', '=', 'sale'),
            ]) - (exclude_orders or self.env['sale.order']).sudo()
            exposure = partner.credit + sum(orders.mapped('amount_to_invoice')) + amount
            if currency.compare_amounts(exposure, limit) > 0:
                reasons.append(self.env._(
                    'Перевищено кредитний ліміт %(limit)s: заборгованість з відкритими замовленнями '
                    'і цією операцією — %(exposure)s',
                    limit=currency.format(limit), exposure=currency.format(exposure)))
        return reasons
