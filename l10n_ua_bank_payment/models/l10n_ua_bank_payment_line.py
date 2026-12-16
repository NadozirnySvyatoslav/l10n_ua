import re

from odoo import api, fields, models

IBAN_UA_RE = re.compile(r'^UA\d{27}$')


def clean_iban(value):
    return re.sub(r'\s+', '', value or '').upper()


class L10nUaBankPaymentLine(models.Model):
    _name = 'l10n_ua.bank.payment.line'
    _description = 'Bank Payment Line'
    _order = 'sequence, id'

    payment_id = fields.Many2one(
        'l10n_ua.bank.payment', string='Payment', required=True,
        ondelete='cascade')
    sequence = fields.Integer(default=10)
    partner_id = fields.Many2one(
        'res.partner', string='Контрагент',
        help='Отримувач. Заповнює назву, ЄДРПОУ і рахунок; потрібен, щоб '
             'провести реєстр (створити оплату в обліку).')
    move_id = fields.Many2one(
        'account.move', string='Рахунок',
        domain="[('move_type', 'in', ('in_invoice', 'in_receipt')), ('state', '=', 'posted'),"
               " ('payment_state', 'not in', ('paid', 'in_payment', 'reversed'))]",
        help='Рахунок постачальника, який оплачує платіжка. Після проведення реєстру '
             'оплату буде зіставлено з ним.')
    recipient_name = fields.Char(string='Recipient', required=True)
    recipient_edrpou = fields.Char(string='EDRPOU/RNOKPP')
    recipient_iban = fields.Char(string='Recipient IBAN', required=True)
    amount = fields.Monetary(
        string='Amount', required=True, currency_field='currency_id')
    vat_amount = fields.Monetary(
        string='У т.ч. ПДВ', currency_field='currency_id',
        help='Сума ПДВ у платежі — для призначення платежу.')
    purpose = fields.Char(string='Payment Purpose')
    currency_id = fields.Many2one(
        'res.currency', related='payment_id.currency_id')
    account_payment_id = fields.Many2one(
        'account.payment', string='Оплата', readonly=True, copy=False,
        help='Оплата в обліку, створена під час проведення реєстру.')

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        partner = self.partner_id.commercial_partner_id
        if not partner:
            return
        self.recipient_name = partner.name
        self.recipient_edrpou = partner._l10n_ua_payment_code()
        bank = partner.bank_ids[:1]
        if bank:
            self.recipient_iban = clean_iban(bank.acc_number)

    @api.onchange('move_id')
    def _onchange_move_id(self):
        move = self.move_id
        if not move:
            return
        self.partner_id = move.commercial_partner_id
        self._onchange_partner_id()
        if move.partner_bank_id:
            self.recipient_iban = clean_iban(move.partner_bank_id.acc_number)
        vals = self.payment_id._line_vals_from_move(move) if self.payment_id else {}
        for key in ('amount', 'vat_amount', 'purpose'):
            if key in vals:
                self[key] = vals[key]
