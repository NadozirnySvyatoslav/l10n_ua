from odoo import fields, models


class CustomerGroup(models.Model):
    _name = 'l10n_ua.customer.group'
    _description = 'Група клієнтів'
    _order = 'sequence, id'
    _check_company_auto = True

    name = fields.Char(string='Група', required=True, translate=True)
    sequence = fields.Integer(default=10)
    is_holding = fields.Boolean(
        string='Підприємства холдингу',
        help='Пов\'язані особи: заборгованість обліковується і показується окремо, '
             'резерв сумнівних боргів не нараховується.')
    payment_term_id = fields.Many2one('account.payment.term', string='Умови оплати за замовчуванням')
    credit_limit = fields.Monetary(string='Кредитний ліміт за замовчуванням')
    overdue_tolerance_days = fields.Integer(
        string='Допустима прострочка, днів', default=0,
        help='Відвантаження блокується, якщо є борг, прострочений більше ніж на стільки днів.')
    company_id = fields.Many2one('res.company', string='Компанія', default=lambda self: self.env.company)
    currency_id = fields.Many2one(
        'res.currency', related='company_id.currency_id', string='Валюта')
    partner_ids = fields.One2many('res.partner', 'l10n_ua_customer_group_id', string='Клієнти')
    active = fields.Boolean(default=True)
