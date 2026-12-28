from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestCreditControl(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.group = cls.env['l10n_ua.customer.group'].create({'name': 'Зовнішні', 'overdue_tolerance_days': 0})
        cls.customer = cls.env['res.partner'].create({
            'name': 'Клієнт 2 (свинокомплекс)',
            'l10n_ua_customer_group_id': cls.group.id,
        })
        cls.customer.credit_limit = 15_000_000
        cls.product = cls.env['product.product'].create({
            'name': 'Комбікорм для свиней (тест)', 'is_storable': True, 'list_price': 15_000,
            'taxes_id': [(6, 0, [])],
        })
        income = cls.env['account.account'].search(
            [('account_type', '=', 'income'), ('company_ids', 'in', cls.env.company.id)], limit=1)
        # Overdue invoice: 2 400 000, due 45 days ago
        invoice = cls.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': cls.customer.id,
            'invoice_date': fields.Date.today() - timedelta(days=60),
            'invoice_date_due': fields.Date.today() - timedelta(days=45),
            'invoice_line_ids': [(0, 0, {'name': 'Комбікорм', 'quantity': 1, 'price_unit': 2_400_000,
                                         'account_id': income.id, 'tax_ids': [(6, 0, [])]})],
        })
        invoice.action_post()
        cls.salesman = cls.env['res.users'].create({
            'name': 'Менеджер з продажу', 'login': 'credit_salesman',
            'group_ids': [(6, 0, [cls.env.ref('sales_team.group_sale_salesman').id,
                                  cls.env.ref('stock.group_stock_user').id])],
        })

    def _order(self, qty=500):
        return self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'user_id': self.salesman.id,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_uom_qty': qty,
                                   'price_unit': 15_000, 'tax_ids': [(6, 0, [])]})],
        })

    def test_overdue_blocks_confirmation_until_release(self):
        self.assertAlmostEqual(self.customer.l10n_ua_overdue_amount, 2_400_000)
        self.assertEqual(self.customer.l10n_ua_overdue_days, 45)
        order = self._order()
        self.assertTrue(order.l10n_ua_credit_blocked)
        self.assertIn('Прострочена', order.l10n_ua_credit_block_reason)
        with self.assertRaises(UserError):
            order.action_confirm()

        action = order.with_user(self.salesman).action_l10n_ua_request_release()
        release = self.env['l10n_ua.credit.release'].browse(action['res_id'])
        release.reason = 'Гарантійний лист, погашення до 15-го'
        release.with_user(self.salesman).action_request()
        self.assertEqual(release.state, 'requested')
        self.assertAlmostEqual(release.overdue_amount, 2_400_000)
        with self.assertRaises(AccessError):
            release.with_user(self.salesman).action_approve()
        release.action_approve()
        self.assertEqual(release.state, 'approved')
        self.assertEqual(release.decided_by, self.env.user)
        order.invalidate_recordset()
        self.assertFalse(order.l10n_ua_credit_blocked)
        order.action_confirm()
        self.assertEqual(order.state, 'sale')

    def test_credit_limit(self):
        self.customer.l10n_ua_credit_check = True
        # pay nothing, but switch off the overdue rule: tolerance 90 days
        self.customer.l10n_ua_overdue_tolerance_days = 90
        order = self._order(qty=900)   # 13.5 M + 2.4 M receivable > 15 M
        self.assertIn('ліміт', order.l10n_ua_credit_block_reason)
        with self.assertRaises(UserError):
            order.action_confirm()
        small = self._order(qty=100)
        small.action_confirm()
        self.assertEqual(small.state, 'sale')

    def test_delivery_blocked_when_debt_appears(self):
        self.customer.l10n_ua_overdue_tolerance_days = 90
        order = self._order(qty=10)
        order.action_confirm()
        self.customer.l10n_ua_overdue_tolerance_days = 0
        picking = order.picking_ids
        self.env['stock.quant']._update_available_quantity(self.product, picking.location_id, 10)
        picking.action_assign()
        picking.move_ids.picked = True
        with self.assertRaises(UserError):
            picking.button_validate()

    def test_aging_view(self):
        rows = self.env['l10n_ua.receivable.aging'].search([('partner_id', '=', self.customer.id)])
        self.assertEqual(rows.bucket, '31_60')
        self.assertAlmostEqual(sum(rows.mapped('amount_31_60')), 2_400_000)

    def test_doubtful_reserve_defaults_and_post(self):
        """The wizard proposes a general journal and the 944 / 38 accounts, so
        the allowance posts without filling them in by hand."""
        company = self.env.company
        expense = self.env['account.account'].create({
            'name': 'Сумнівні та безнадійні борги', 'code': '944999', 'account_type': 'expense',
            'company_ids': [(6, 0, company.ids)]})
        reserve = self.env['account.account'].create({
            'name': 'Резерв сумнівних боргів', 'code': '389999', 'account_type': 'asset_receivable',
            'reconcile': True, 'company_ids': [(6, 0, company.ids)]})
        wizard = self.env['l10n_ua.doubtful.reserve'].create({})
        self.assertEqual(wizard.journal_id.type, 'general')
        self.assertTrue(wizard.expense_account_id.code.startswith('944'))
        self.assertTrue(wizard.reserve_account_id.code.startswith('38'))
        wizard.write({'expense_account_id': expense.id, 'reserve_account_id': reserve.id})
        action = wizard.action_compute()
        self.assertEqual(action['name'], 'Резерв сумнівних боргів')
        self.assertAlmostEqual(wizard.amount_total, 240_000)
        move = self.env['account.move'].browse(wizard.action_post()['res_id'])
        self.assertEqual(move.state, 'posted')
        self.assertAlmostEqual(sum(move.line_ids.filtered(lambda l: l.account_id == expense).mapped('debit')), 240_000)
        # the allowance is not a customer debt: the aging report leaves it out
        self.env.flush_all()
        self.assertFalse(self.env['l10n_ua.receivable.aging'].search([('partner_id', '=', False)]))
