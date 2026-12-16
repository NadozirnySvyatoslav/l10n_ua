"""Реєстр платежів постачальникам: створення з рахунків і проведення."""
from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged


def _iban(bank_code, account):
    """IBAN України з правильною контрольною сумою."""
    bban = f'{bank_code:06d}{account:019d}'
    digits = ''.join(str(int(c, 36)) for c in bban + 'UA00')
    check = 98 - int(digits) % 97
    return f'UA{check:02d}{bban}'


@tagged('post_install', '-at_install')
class TestPaymentRegistry(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.company_registry = '33344455'
        own_bank = cls.env['res.partner.bank'].create({
            'acc_number': _iban(322313, 26001000001), 'partner_id': cls.company.partner_id.id})
        cls.journal = cls.env['account.journal'].create({
            'name': 'Укрексімбанк', 'code': 'TEXIM', 'type': 'bank',
            'bank_account_id': own_bank.id})
        cls.vendor = cls.env['res.partner'].create({
            'name': 'ТОВ «Постачальник»', 'is_company': True, 'company_registry': '12345678'})
        cls.vendor_iban = _iban(300346, 26002000002)
        cls.env['res.partner.bank'].create({
            'acc_number': cls.vendor_iban, 'partner_id': cls.vendor.id})
        cls.vat = cls.env['account.tax'].create({
            'name': 'ПДВ 20% (тест)', 'amount': 20, 'amount_type': 'percent',
            'type_tax_use': 'purchase'})
        cls.goods = cls.env['product.product'].create({'name': 'Папір', 'type': 'consu'})
        cls.service = cls.env['product.product'].create({'name': 'Доставка', 'type': 'service'})

    def _bill(self, product, price, tax=True, ref='15'):
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': self.vendor.id,
            'ref': ref,
            'invoice_date': fields.Date.from_string('2026-12-02'),
            'invoice_line_ids': [Command.create({
                'product_id': product.id, 'quantity': 1, 'price_unit': price,
                'tax_ids': [Command.set(self.vat.ids if tax else [])],
            })],
        })
        bill.action_post()
        return bill

    def _wizard(self, bills):
        return self.env['l10n_ua.bank.payment.registry.wizard'].with_context(
            active_model='account.move', active_ids=bills.ids,
        ).create({'journal_id': self.journal.id})

    def test_registry_from_bills(self):
        goods_bill = self._bill(self.goods, 1000)
        service_bill = self._bill(self.service, 500, tax=False, ref='16')
        wizard = self._wizard(goods_bill | service_bill)
        self.assertAlmostEqual(wizard.total_amount, 1700)
        registry = self.env['l10n_ua.bank.payment'].browse(wizard.action_create()['res_id'])
        self.assertEqual(registry.journal_id, self.journal)
        self.assertEqual(registry.payer_account_id, self.journal.bank_account_id)
        self.assertEqual(len(registry.line_ids), 2)
        first = registry.line_ids.filtered(lambda l: l.move_id == goods_bill)
        self.assertEqual(first.recipient_edrpou, '12345678')
        self.assertEqual(first.recipient_iban, self.vendor_iban)
        self.assertAlmostEqual(first.amount, 1200)
        self.assertAlmostEqual(first.vat_amount, 200)
        self.assertEqual(
            first.purpose,
            'Оплата за товари згідно рахунку № 15 від 02.12.2026, у т.ч. ПДВ 20% 200,00 грн')
        second = registry.line_ids - first
        self.assertEqual(
            second.purpose, 'Оплата за послуги згідно рахунку № 16 від 02.12.2026, без ПДВ')
        self.assertAlmostEqual(registry.total_amount, 1700)

    def test_partial_residual_and_vat_share(self):
        bill = self._bill(self.goods, 1000)
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=bill.ids,
        ).create({'journal_id': self.journal.id, 'amount': 600})._create_payments()
        registry = self.env['l10n_ua.bank.payment']._create_from_moves(bill, self.journal)
        line = registry.line_ids
        self.assertAlmostEqual(line.amount, 600)
        self.assertAlmostEqual(line.vat_amount, 100)

    def test_post_registry_pays_bills(self):
        bill = self._bill(self.goods, 1000)
        registry = self.env['l10n_ua.bank.payment']._create_from_moves(bill, self.journal)
        # Рядок без рахунку — звичайна оплата постачальнику.
        registry.line_ids = [Command.create({
            'partner_id': self.vendor.id, 'recipient_name': self.vendor.name,
            'recipient_edrpou': '12345678', 'recipient_iban': self.vendor_iban,
            'amount': 50, 'purpose': 'Аванс за доставку, без ПДВ'})]
        registry.action_generate_file()
        self.assertEqual(registry.unposted_count, 2)
        registry.action_post_payments()
        self.assertEqual(registry.unposted_count, 0)
        self.assertEqual(registry.account_payment_count, 2)
        self.assertIn(bill.payment_state, ('in_payment', 'paid'))
        payments = registry.line_ids.account_payment_id
        self.assertEqual(payments.journal_id, self.journal)
        self.assertEqual(set(payments.mapped('state')) - {'in_process', 'paid'}, set())
        advance = registry.line_ids.filtered(lambda l: not l.move_id).account_payment_id
        self.assertEqual(advance.memo, 'Аванс за доставку, без ПДВ')
        self.assertEqual(advance.partner_bank_id.acc_number.replace(' ', ''), self.vendor_iban)
        # Повторне проведення нічого не дублює.
        registry.action_post_payments()
        self.assertEqual(registry.account_payment_count, 2)

    def test_post_requires_partner_and_journal(self):
        registry = self.env['l10n_ua.bank.payment'].create({
            'payer_account_id': self.journal.bank_account_id.id,
            'line_ids': [Command.create({
                'recipient_name': 'Хтось', 'recipient_iban': self.vendor_iban,
                'recipient_edrpou': '12345678', 'amount': 10})],
        })
        with self.assertRaisesRegex(UserError, 'банківський журнал'):
            registry.action_post_payments()
        registry.journal_id = self.journal
        with self.assertRaisesRegex(UserError, 'контрагента'):
            registry.action_post_payments()

    def test_checks_iban_and_code(self):
        registry = self.env['l10n_ua.bank.payment'].create({
            'journal_id': self.journal.id,
            'line_ids': [Command.create({
                'recipient_name': 'Хтось', 'recipient_iban': '26001234567890',
                'recipient_edrpou': '12345678', 'amount': 10})],
        })
        with self.assertRaisesRegex(UserError, 'IBAN'):
            registry.action_generate_file()
        registry.line_ids.recipient_iban = self.vendor_iban
        registry.line_ids.recipient_edrpou = ''
        with self.assertRaisesRegex(UserError, 'ЄДРПОУ'):
            registry.action_generate_file()

    def test_line_onchange_from_bill(self):
        bill = self._bill(self.goods, 100)
        registry = self.env['l10n_ua.bank.payment'].create({'journal_id': self.journal.id})
        with Form(registry) as form:
            with form.line_ids.new() as line:
                line.move_id = bill
            self.assertTrue(True)
        line = registry.line_ids
        self.assertEqual(line.partner_id, self.vendor)
        self.assertAlmostEqual(line.amount, 120)
        self.assertIn('№ 15', line.purpose)

    def test_foreign_currency_bill_refused(self):
        eur = self.env.ref('base.EUR')
        eur.active = True
        if eur == self.company.currency_id:
            self.skipTest('company currency is EUR')
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': self.vendor.id, 'currency_id': eur.id,
            'invoice_date': fields.Date.today(),
            'invoice_line_ids': [Command.create({'name': 'x', 'quantity': 1, 'price_unit': 10})],
        })
        bill.action_post()
        with self.assertRaisesRegex(UserError, 'валюті'):
            self.env['l10n_ua.bank.payment']._create_from_moves(bill, self.journal)
