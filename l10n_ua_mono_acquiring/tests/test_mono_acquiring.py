"""Monobank Acquiring — логіка кошика/журналу (без мережі)."""

from unittest.mock import MagicMock, patch

from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.exceptions import AccessError, UserError

from odoo.addons.l10n_ua_mono_acquiring.models import mono_mixin


@tagged('post_install', '-at_install')
class TestMonoAcquiring(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.partner = cls.env['res.partner'].create({'name': 'Клієнт'})
        cls.product = cls.env['product.product'].create({
            'name': 'Товар', 'list_price': 100.0, 'default_code': 'P1'})
        cls.journal = cls.env['account.journal'].create({
            'name': 'Mono', 'type': 'bank', 'code': 'MONO',
            'company_id': cls.company.id,
            'mono_acquiring_token': 'test-token'})

    def _sale(self):
        return self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'order_line': [(0, 0, {
                'product_id': self.product.id,
                'product_uom_qty': 2, 'price_unit': 100.0})]})

    def _invoice(self):
        return self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.partner.id,
            'invoice_line_ids': [(0, 0, {
                'product_id': self.product.id,
                'quantity': 3, 'price_unit': 100.0})]})

    # --- Журнал з токеном ---

    def test_journal_resolved(self):
        so = self._sale()
        self.assertEqual(so._get_mono_acquiring_journal(), self.journal)

    def test_journal_missing_raises(self):
        self.journal.mono_acquiring_token = False
        so = self._sale()
        with self.assertRaises(UserError):
            so._get_mono_acquiring_journal()

    def test_token_restricted_to_account_manager(self):
        """#766: продавець токен не читає, але журнал для посилання
        знаходиться (пошук і читання токена — через sudo)."""
        self.assertEqual(
            self.journal._fields['mono_acquiring_token'].groups,
            'account.group_account_manager')
        salesman = new_test_user(
            self.env, login='mono_sales',
            groups='base.group_user,sales_team.group_sale_salesman_all_leads')
        journal = self.journal.with_user(salesman)
        with self.assertRaises(AccessError):
            journal.read(['mono_acquiring_token'])
        so = self._sale().with_user(salesman)
        found = so._get_mono_acquiring_journal()
        self.assertEqual(found, self.journal)
        self.assertFalse(found.env.su)

    # --- Кошик / сума ---

    def test_sale_basket_and_amount(self):
        so = self._sale()
        self.assertAlmostEqual(so._mono_amount(), so.amount_total, places=2)
        basket = so._mono_basket()
        self.assertEqual(len(basket), 1)
        line = basket[0]
        self.assertEqual(line['qty'], 2)
        # sum — ціна за одиницю в копійках (200 subtotal / 2 = 100.00 → 10000)
        self.assertEqual(line['sum'], 10000)
        self.assertEqual(line['code'], 'P1')

    def test_invoice_basket_and_amount(self):
        inv = self._invoice()
        self.assertAlmostEqual(inv._mono_amount(), inv.amount_residual, places=2)
        basket = inv._mono_basket()
        self.assertEqual(len(basket), 1)
        self.assertEqual(basket[0]['qty'], 3)
        self.assertEqual(basket[0]['sum'], 10000)

    def test_invoice_wrong_type_blocked(self):
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': self.partner.id})
        with self.assertRaises(UserError):
            bill.action_create_mono_link()

    # --- Валюта посилання (A2) ---

    def _create_link(self, record):
        resp = MagicMock(status_code=200)
        resp.json.return_value = {'pageUrl': 'https://pay/x', 'invoiceId': 'i1'}
        with patch.object(mono_mixin.requests, 'post',
                          return_value=resp) as post:
            record.action_create_mono_link()
        return post.call_args.kwargs['json']

    def test_link_uses_document_currency(self):
        usd = self.env.ref('base.USD')
        usd.active = True
        inv = self._invoice()
        inv.currency_id = usd
        inv.action_post()
        payload = self._create_link(inv)
        self.assertEqual(payload['ccy'], 840)
        expected = int(round(inv.amount_residual * 100))
        self.assertEqual(payload['amount'], expected)
        self.assertEqual(inv.mono_ccy, 840)
        self.assertEqual(inv.mono_amount, expected)
        self.assertEqual(inv.mono_invoice_id, 'i1')

    def test_link_uah(self):
        uah = self.env.ref('base.UAH')
        uah.active = True
        inv = self._invoice()
        inv.currency_id = uah
        inv.action_post()
        self.assertEqual(self._create_link(inv)['ccy'], 980)

    def test_link_currency_without_code_blocked(self):
        inv = self._invoice()
        inv.action_post()
        inv.currency_id.sudo().iso_numeric = False
        with self.assertRaises(UserError):
            inv.action_create_mono_link()

    def test_sale_write_clears_link(self):
        so = self._sale()
        so.mono_payment_link = 'https://x'
        so.mono_invoice_id = 'inv1'
        so.write({'order_line': [(0, 0, {
            'product_id': self.product.id, 'product_uom_qty': 1,
            'price_unit': 50.0})]})
        self.assertFalse(so.mono_payment_link)
        self.assertFalse(so.mono_invoice_id)
