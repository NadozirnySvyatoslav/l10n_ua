from odoo import api, fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    l10n_ua_customer_group_id = fields.Many2one(
        'l10n_ua.customer.group', string='Група клієнтів', tracking=True, company_dependent=False)
    l10n_ua_is_holding = fields.Boolean(related='l10n_ua_customer_group_id.is_holding', string='Холдинг')
    l10n_ua_credit_check = fields.Boolean(
        string='Кредитний контроль', default=True, tracking=True,
        help='Перевіряти ліміт і прострочку перед підтвердженням замовлення і відвантаженням.')
    l10n_ua_overdue_tolerance_days = fields.Integer(
        string='Допустима прострочка, днів', tracking=True,
        help='Порожньо (0) — береться з групи клієнтів.')
    l10n_ua_overdue_amount = fields.Monetary(
        string='Прострочена заборгованість', compute='_compute_l10n_ua_overdue',
        currency_field='currency_id')
    l10n_ua_overdue_days = fields.Integer(string='Найбільша прострочка, днів', compute='_compute_l10n_ua_overdue')
    l10n_ua_open_orders_amount = fields.Monetary(
        string='Відкриті замовлення (не виставлено)', compute='_compute_l10n_ua_overdue',
        currency_field='currency_id')
    l10n_ua_credit_available = fields.Monetary(
        string='Доступний кредит', compute='_compute_l10n_ua_overdue', currency_field='currency_id')
    l10n_ua_credit_release_ids = fields.One2many(
        'l10n_ua.credit.release', 'partner_id', string='Дозволи на відвантаження')

    def _l10n_ua_tolerance_days(self):
        self.ensure_one()
        partner = self.commercial_partner_id
        return partner.l10n_ua_overdue_tolerance_days or partner.l10n_ua_customer_group_id.overdue_tolerance_days

    def _l10n_ua_overdue_lines(self, date=None):
        date = date or fields.Date.context_today(self)
        # Sales people decide on orders without access to accounting.
        return self.env['account.move.line'].sudo().search([
            ('partner_id', 'child_of', self.commercial_partner_id.ids),
            ('account_type', '=', 'asset_receivable'),
            ('parent_state', '=', 'posted'),
            ('reconciled', '=', False),
            ('amount_residual', '>', 0),
            ('date_maturity', '<', date),
            ('company_id', 'in', self.env.companies.ids),
        ])

    @api.depends_context('company')
    def _compute_l10n_ua_overdue(self):
        today = fields.Date.context_today(self)
        for partner in self:
            if not partner.id:
                partner.l10n_ua_overdue_amount = partner.l10n_ua_overdue_days = 0
                partner.l10n_ua_open_orders_amount = partner.l10n_ua_credit_available = 0
                continue
            lines = partner._l10n_ua_overdue_lines(today)
            partner.l10n_ua_overdue_amount = sum(lines.mapped('amount_residual'))
            partner.l10n_ua_overdue_days = max([(today - l.date_maturity).days for l in lines] or [0])
            orders = self.env['sale.order'].sudo().search([
                ('partner_id', 'child_of', partner.commercial_partner_id.id),
                ('state', '=', 'sale'),
            ])
            partner.l10n_ua_open_orders_amount = sum(orders.mapped('amount_to_invoice'))
            commercial = partner.commercial_partner_id.sudo()
            limit = commercial.credit_limit
            partner.l10n_ua_credit_available = limit - commercial.credit \
                - partner.l10n_ua_open_orders_amount if limit else 0.0

    @api.onchange('l10n_ua_customer_group_id')
    def _onchange_l10n_ua_customer_group_id(self):
        group = self.l10n_ua_customer_group_id
        if group.payment_term_id and not self.property_payment_term_id:
            self.property_payment_term_id = group.payment_term_id
        if group.credit_limit and not self.credit_limit:
            self.credit_limit = group.credit_limit
            self.use_partner_credit_limit = True

    def action_l10n_ua_send_reminder(self):
        """E-mail the customer the list of overdue documents."""
        template = self.env.ref('l10n_ua_sale_credit_control.mail_template_overdue_reminder')
        for partner in self:
            if partner._l10n_ua_overdue_lines():
                partner.message_post_with_source(template, subtype_xmlid='mail.mt_comment')
        return True

    def action_l10n_ua_open_aging(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Заборгованість: %s', self.display_name),
            'res_model': 'l10n_ua.receivable.aging',
            'view_mode': 'list,pivot',
            'domain': [('partner_id', 'child_of', self.commercial_partner_id.id)],
        }
