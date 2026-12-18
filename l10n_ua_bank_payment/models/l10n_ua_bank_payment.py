import base64

from lxml import etree

from odoo import models, fields, api, _
from odoo.exceptions import UserError
from odoo.tools import float_is_zero

from . import payment_formats
from .l10n_ua_bank_payment_line import IBAN_UA_RE, clean_iban

# Призначення платежу в СЕП НБУ — до 160 символів.
PURPOSE_MAX = 160


class L10nUaBankPayment(models.Model):
    """Вихідне платіжне доручення / пакет із КЕП-підписом (#199).

    Формує платіжний файл (пакет доручень), підписує його КЕП на стороні
    браузера через ``l10n_ua.sign.mixin`` (ключ/пароль не покидають клієнт)
    і фіксує стан підписано/відправлено. Фактична передача у банк —
    завантаження підписаного пакета в клієнт-банк (або API-провайдер).
    """
    _name = 'l10n_ua.bank.payment'
    _description = 'Bank Payment Order (КЕП)'
    _inherit = ['mail.thread', 'l10n_ua.sign.mixin']
    _order = 'payment_date desc, id desc'

    name = fields.Char(
        string='Reference', required=True, default='New', copy=False,
        tracking=True)
    company_id = fields.Many2one(
        'res.company', required=True, default=lambda self: self.env.company)
    journal_id = fields.Many2one(
        'account.journal', string='Банківський журнал', tracking=True,
        domain="[('type', '=', 'bank'), ('company_id', '=', company_id)]",
        help='Журнал рахунку, з якого платимо. Потрібен, щоб провести реєстр — '
             'створити оплати в обліку.')
    payer_account_id = fields.Many2one(
        'res.partner.bank', string='Payer Account', required=True,
        compute='_compute_payer_account_id', store=True, readonly=False,
        precompute=True, tracking=True)
    payment_date = fields.Date(
        string='Date', required=True, default=fields.Date.context_today,
        tracking=True)
    file_format = fields.Selection(
        payment_formats.FORMATS, string='Format', required=True,
        compute='_compute_file_format', store=True, readonly=False, precompute=True,
        help='Формат файлу для імпорту в клієнт-банк. Визначається за МФО '
             'рахунку платника; можна змінити вручну.')

    line_ids = fields.One2many(
        'l10n_ua.bank.payment.line', 'payment_id', string='Payments')
    total_amount = fields.Monetary(
        string='Total', compute='_compute_total', store=True,
        currency_field='currency_id')
    currency_id = fields.Many2one(
        'res.currency', related='company_id.currency_id')

    file_data = fields.Binary(string='Payment File', readonly=True, copy=False)
    file_name = fields.Char(string='File Name', readonly=True, copy=False)
    signature_data = fields.Binary(
        string='КЕП Signature', readonly=True, copy=False)
    signer_info = fields.Char(string='Signed By', readonly=True, copy=False)
    receipt = fields.Char(string='Bank Receipt', readonly=True, copy=False)

    state = fields.Selection([
        ('draft', 'Draft'),
        ('generated', 'File Generated'),
        ('signed', 'Signed'),
        ('sent', 'Sent'),
    ], string='Status', default='draft', tracking=True, copy=False)

    unposted_count = fields.Integer(compute='_compute_unposted_count')
    account_payment_count = fields.Integer(compute='_compute_unposted_count')

    @api.depends('journal_id')
    def _compute_payer_account_id(self):
        for rec in self:
            if rec.journal_id.bank_account_id:
                rec.payer_account_id = rec.journal_id.bank_account_id

    @api.depends('payer_account_id')
    def _compute_file_format(self):
        for rec in self:
            iban = clean_iban(rec.payer_account_id.acc_number)
            rec.file_format = payment_formats.format_for_iban(iban) or rec.file_format or 'xml'

    @api.depends('line_ids.account_payment_id')
    def _compute_unposted_count(self):
        for rec in self:
            rec.unposted_count = len(rec.line_ids.filtered(lambda l: not l.account_payment_id))
            rec.account_payment_count = len(rec.line_ids.account_payment_id)

    @api.depends('line_ids.amount')
    def _compute_total(self):
        for rec in self:
            rec.total_amount = sum(rec.line_ids.mapped('amount'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'l10n_ua.bank.payment') or 'New'
        return super().create(vals_list)

    def _company_edrpou(self):
        company = self.company_id
        return (getattr(company, 'company_registry', False)
                or (company.vat or '').replace('UA', '').strip() or '')

    def _render_xml(self):
        """Узагальнений XML-пакет платіжних доручень (windows-1251)."""
        self.ensure_one()
        root = etree.Element('PaymentOrder')
        root.set('company', self.company_id.name or '')
        root.set('edrpou', self._company_edrpou())
        root.set('payer_account',
                 (self.payer_account_id.acc_number or '').replace(' ', ''))
        root.set('date', self.payment_date.strftime('%d.%m.%Y'))
        root.set('count', str(len(self.line_ids)))
        root.set('total', '%.2f' % self.total_amount)
        for line in self.line_ids:
            p = etree.SubElement(root, 'Payment')
            etree.SubElement(p, 'Recipient').text = line.recipient_name or ''
            etree.SubElement(p, 'Edrpou').text = line.recipient_edrpou or ''
            etree.SubElement(p, 'Account').text = (
                line.recipient_iban or '').replace(' ', '')
            etree.SubElement(p, 'Amount').text = '%.2f' % line.amount
            etree.SubElement(p, 'Purpose').text = line.purpose or ''
        return etree.tostring(
            root, xml_declaration=True, encoding='windows-1251',
            pretty_print=True)

    def _format_rows(self):
        self.ensure_one()
        company = self.company_id
        payer_iban = clean_iban(self.payer_account_id.acc_number)
        return [{
            'number': '%s-%d' % ((self.name or '').rsplit('/', 1)[-1], index),
            'date': self.payment_date,
            'amount': line.amount,
            'purpose': line.purpose or '',
            'vat_amount': line.vat_amount,
            'payer_name': company.name or '',
            'payer_code': self._company_edrpou(),
            'payer_iban': payer_iban,
            'name': line.recipient_name or '',
            'code': (line.recipient_edrpou or '').strip(),
            'iban': clean_iban(line.recipient_iban),
        } for index, line in enumerate(self.line_ids, start=1)]

    def _render_file(self):
        """Вміст файлу і розширення для вибраного формату."""
        self.ensure_one()
        renderer = payment_formats.RENDERERS.get(self.file_format)
        content = renderer(self._format_rows()) if renderer else self._render_xml()
        return content, payment_formats.EXTENSIONS.get(self.file_format, 'xml')

    # --- Реєстр із рахунків постачальників ---
    @api.model
    def _purpose_from_move(self, move, amount, vat):
        """«Оплата за товари згідно рахунку № 15 від 02.12.2026, у т.ч. ПДВ 20% 200,00 грн»."""
        products = move.invoice_line_ids.product_id
        kinds = set(products.mapped('type'))
        if kinds == {'service'}:
            what = 'послуги'
        elif kinds and 'service' not in kinds:
            what = 'товари'
        else:
            what = 'товари та послуги'
        number = move.ref or move.name
        date = (move.invoice_date or move.date).strftime('%d.%m.%Y')
        currency = move.currency_id
        if float_is_zero(vat, precision_rounding=currency.rounding):
            tail = 'без ПДВ'
        else:
            rates = {
                t.amount for t in move.invoice_line_ids.tax_ids
                if t.amount_type == 'percent' and t.amount > 0
            }
            rate = f' {next(iter(rates)):g}%' if len(rates) == 1 else ''
            amount_text = f'{vat:,.2f}'.replace(',', ' ').replace('.', ',')
            tail = 'у т.ч. ПДВ%s %s грн' % (rate, amount_text)
        purpose = 'Оплата за %s згідно рахунку № %s від %s, %s' % (what, number, date, tail)
        return purpose[:PURPOSE_MAX]

    @api.model
    def _line_vals_from_move(self, move):
        """Значення рядка реєстру для неоплаченого залишку рахунку постачальника."""
        company_currency = move.company_id.currency_id
        if move.currency_id != company_currency:
            raise UserError(_(
                'Рахунок %s у валюті %s: реєстр платежів формує лише платежі в гривні.',
                move.display_name, move.currency_id.name))
        amount = move.amount_residual
        vat = move.amount_tax * amount / move.amount_total if move.amount_total else 0.0
        vat = company_currency.round(vat)
        partner = move.commercial_partner_id
        bank = move.partner_bank_id or partner.bank_ids[:1]
        return {
            'partner_id': partner.id,
            'move_id': move.id,
            'recipient_name': partner.name,
            'recipient_edrpou': partner._l10n_ua_payment_code(),
            'recipient_iban': clean_iban(bank.acc_number),
            'amount': amount,
            'vat_amount': vat,
            'purpose': self._purpose_from_move(move, amount, vat),
        }

    @api.model
    def _create_from_moves(self, moves, journal, payment_date=None):
        """Реєстр платежів з рахунків постачальників: рядок на кожен рахунок."""
        moves = moves.filtered(
            lambda m: m.move_type in ('in_invoice', 'in_receipt') and m.state == 'posted'
            and m.payment_state not in ('paid', 'in_payment', 'reversed'))
        if not moves:
            raise UserError(_('Серед вибраних немає проведених неоплачених рахунків постачальників.'))
        if not journal.bank_account_id:
            raise UserError(_('У журналі %s не вказано банківський рахунок (IBAN).', journal.display_name))
        lines = [fields.Command.create(self._line_vals_from_move(move))
                 for move in moves.sorted(lambda m: (m.invoice_date_due or m.date, m.id))]
        return self.create({
            'company_id': journal.company_id.id,
            'journal_id': journal.id,
            'payer_account_id': journal.bank_account_id.id,
            'payment_date': payment_date or fields.Date.context_today(self),
            'line_ids': lines,
        })

    # --- Проведення ---
    def action_post_payments(self):
        """Провести реєстр: оплата в обліку на кожен рядок.

        Рядок із рахунком — оплата через стандартний майстер реєстрації оплати,
        тож вона одразу зіставляється з рахунком; без рахунку — вихідна оплата
        постачальнику. Банківська виписка потім звіряється з цими оплатами.
        """
        for rec in self:
            if not rec.journal_id:
                raise UserError(_('Вкажіть банківський журнал реєстру %s.', rec.name))
            for line in rec.line_ids.filtered(lambda l: not l.account_payment_id):
                if not line.partner_id:
                    raise UserError(_(
                        'Рядок «%s»: оберіть контрагента, щоб створити оплату.', line.recipient_name))
                line.account_payment_id = rec._create_account_payment(line)
            rec.message_post(body=_('Реєстр проведено: створено оплати в обліку (%s).',
                                    len(rec.line_ids.account_payment_id)))
        return True

    def _create_account_payment(self, line):
        self.ensure_one()
        partner_bank = self.env['res.partner.bank'].search([
            ('partner_id', 'child_of', line.partner_id.commercial_partner_id.id),
        ]).filtered(lambda b: clean_iban(b.acc_number) == clean_iban(line.recipient_iban))[:1]
        if line.move_id:
            register = self.env['account.payment.register'].with_context(
                active_model='account.move', active_ids=line.move_id.ids,
            ).create({
                'journal_id': self.journal_id.id,
                'payment_date': self.payment_date,
                'amount': line.amount,
                'communication': line.purpose or line.move_id.ref or line.move_id.name,
                **({'partner_bank_id': partner_bank.id} if partner_bank else {}),
            })
            return register._create_payments()[:1]
        payment = self.env['account.payment'].create({
            'payment_type': 'outbound',
            'partner_type': 'supplier',
            'partner_id': line.partner_id.commercial_partner_id.id,
            'amount': line.amount,
            'date': self.payment_date,
            'journal_id': self.journal_id.id,
            'memo': line.purpose,
            **({'partner_bank_id': partner_bank.id} if partner_bank else {}),
        })
        payment.action_post()
        return payment

    def action_view_account_payments(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Оплати'),
            'res_model': 'account.payment',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.line_ids.account_payment_id.ids)],
        }

    def _check_ready(self):
        self.ensure_one()
        if not self.line_ids:
            raise UserError(_('Додайте хоча б одне платіжне доручення.'))
        if not self.payer_account_id.acc_number:
            raise UserError(_('У рахунку платника не заповнено номер/IBAN.'))
        if self.file_format in payment_formats.RENDERERS:
            if not IBAN_UA_RE.match(clean_iban(self.payer_account_id.acc_number)):
                raise UserError(_('Рахунок платника має бути IBAN України (UA + 27 цифр).'))
            if not self._company_edrpou():
                raise UserError(_('Заповніть код ЄДРПОУ компанії: без нього банк не прийме файл.'))
        for line in self.line_ids:
            if line.amount <= 0:
                raise UserError(_('Сума платежу має бути додатною (рядок «%s»).')
                                % (line.recipient_name or ''))
            if not line.recipient_iban:
                raise UserError(_('Не вказано рахунок отримувача «%s».')
                                % (line.recipient_name or ''))
            if not IBAN_UA_RE.match(clean_iban(line.recipient_iban)):
                raise UserError(_('Рахунок отримувача «%s» — не IBAN України (UA + 27 цифр): %s')
                                % (line.recipient_name or '', line.recipient_iban))
            if not (line.recipient_edrpou or '').strip():
                raise UserError(_('Не вказано ЄДРПОУ / РНОКПП отримувача «%s».')
                                % (line.recipient_name or ''))

    def action_generate_file(self):
        self.ensure_one()
        self._check_ready()
        content, extension = self._render_file()
        self.write({
            'file_data': base64.b64encode(content),
            'file_name': 'payment_%s.%s' % (
                (self.name or 'order').replace('/', '_'), extension),
            'state': 'generated',
        })
        return True

    def action_mark_sent(self):
        for rec in self:
            if rec.state != 'signed':
                raise UserError(_('Спершу підпишіть пакет КЕП.'))
            rec.state = 'sent'
        return True

    # --- l10n_ua.sign.mixin ---
    def kep_prepare_signing(self):
        self.ensure_one()
        if self.state == 'draft' or not self.file_data:
            self.action_generate_file()
        return {
            'auth_subject': None,
            'documents': [{
                'name': 'payment',
                'data_b64': self.file_data.decode()
                if isinstance(self.file_data, bytes) else self.file_data,
                'format': 'cades',
                'filename': self.file_name or 'payment.xml',
            }],
        }

    def kep_submit_signed(self, signed, auth_signature=None):
        self.ensure_one()
        signature = (signed or {}).get('payment')
        if not signature:
            raise UserError(_('Не отримано підпис платіжного пакета.'))
        self.write({
            'signature_data': signature,
            'state': 'signed',
        })
        self.message_post(body=_('Платіжний пакет підписано КЕП.'))
        return {'ok': True, 'state': 'signed'}
