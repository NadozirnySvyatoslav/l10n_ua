from odoo.tests import tagged

from odoo.addons.l10n_ua_feedmill.tests.test_feedmill_cost import TestFeedmillCost


@tagged('post_install', '-at_install')
class TestPricing(TestFeedmillCost):
    """Pricing and customer profitability on top of the cost test fixtures
    (planned cost of the feed: 14 495 grn/t)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pricelist_ext = cls.env['product.pricelist'].create({'name': 'Зовнішні (тест)'})
        cls.external = cls.env['l10n_ua.customer.group'].create({
            'name': 'Зовнішні (тест)', 'target_margin': 20.0, 'margin_base': 'price',
            'cost_basis': 'planned', 'pricelist_id': cls.pricelist_ext.id, 'financing_rate': 16.0,
        })
        cls.holding = cls.env['l10n_ua.customer.group'].create({
            'name': 'Холдинг (тест)', 'is_holding': True, 'target_margin': 10.0, 'margin_base': 'cost',
            'cost_basis': 'replacement',
        })
        cls.customer = cls.env['res.partner'].create({
            'name': 'Клієнт 1 (тест)', 'l10n_ua_customer_group_id': cls.external.id,
            'l10n_ua_delivery_cost_per_t': 300.0,
        })
        cls.env['l10n_ua.market.price'].create({'product_id': cls.wheat.id, 'date': '2026-11-01', 'price': 12_000})

    def test_recommended_prices(self):
        self._receive(self._purchase(100, 10_000), 100)
        self.plan.action_approve()
        wizard = self.env['l10n_ua.price.recommendation'].create({
            'date': '2026-11-15',
            'group_ids': [(6, 0, (self.external | self.holding).ids)],
            'product_ids': [(6, 0, self.feed.ids)],
        })
        wizard.action_compute()
        ext = wizard.line_ids.filtered(lambda l: l.group_id == self.external)
        hold = wizard.line_ids.filtered(lambda l: l.group_id == self.holding)
        self.assertAlmostEqual(ext.planned, 14_495)
        self.assertAlmostEqual(ext.recommended_price, 14_495 / 0.8, places=2)
        # replacement: wheat at the market 12 000 instead of the plan 10 000
        self.assertAlmostEqual(hold.replacement, 14_495 + 0.5 * 2_000, places=2)
        self.assertAlmostEqual(hold.expected, 14_495 + 0.5 * 595, places=2)
        self.assertAlmostEqual(hold.recommended_price, (14_495 + 1_000) * 1.1, places=2)
        self.assertAlmostEqual(hold.material_market, 12_000)
        # list price 18 000 for the external group: 19.47 % < 20 %
        self.assertTrue(ext.below_target)
        ext.selected = True
        wizard.action_apply()
        self.assertAlmostEqual(self.pricelist_ext._get_product_price(self.feed, 1.0), 14_495 / 0.8, places=2)
        ext = wizard.line_ids.filtered(lambda l: l.group_id == self.external)
        self.assertFalse(ext.below_target)

    def test_order_margin_warning(self):
        self.plan.action_approve()
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'order_line': [(0, 0, {'product_id': self.feed.id, 'product_uom_qty': 10, 'price_unit': 17_000})],
        })
        line = order.order_line
        self.assertAlmostEqual(line.l10n_ua_basis_cost, 14_495)
        self.assertTrue(line.l10n_ua_below_target)
        self.assertTrue(order.l10n_ua_margin_warning)
        self.assertTrue(order.l10n_ua_own_delivery)
        line.price_unit = 18_200
        self.assertFalse(line.l10n_ua_below_target)
        self.assertFalse(order.l10n_ua_margin_warning)
        # the standard order margin uses the same cost: one margin on the form
        self.assertAlmostEqual(line.purchase_price, 14_495)
        self.assertAlmostEqual(order.margin_percent * 100, line.l10n_ua_margin_pct, places=2)

    def test_customer_profitability(self):
        self._receive(self._purchase(100, 10_000), 100)
        self.plan.action_approve()
        mo, lot = self._produce(50, 25.5, 25.0)
        lot.l10n_ua_quality_state = 'approved'
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'payment_term_id': self.env.ref('account.account_payment_term_30days').id,
            'order_line': [(0, 0, {'product_id': self.feed.id, 'product_uom_qty': 10, 'price_unit': 18_000,
                                   'tax_ids': [(6, 0, [])]})],
        })
        order.action_confirm()
        # a confirmed order keeps the cost of the customer group (sale_stock_margin
        # would switch it to the stock cost): the margin agrees with the warning
        self.assertAlmostEqual(order.order_line.purchase_price, order.order_line.l10n_ua_basis_cost)
        picking = order.picking_ids
        picking.move_ids.move_line_ids.unlink()
        picking.move_ids.write({'move_line_ids': [(0, 0, {
            'product_id': self.feed.id, 'lot_id': lot.id, 'quantity': 10,
            'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id,
            'product_uom_id': self.feed.uom_id.id,
        })]})
        picking.move_ids.picked = True
        picking.button_validate()
        self.assertAlmostEqual(order.order_line.purchase_price, order.order_line.l10n_ua_basis_cost)
        invoice = order._create_invoices()
        invoice.action_post()
        report = self.env['l10n_ua.customer.profitability'].create({
            'date_from': invoice.date, 'date_to': invoice.date,
        })
        report.action_compute()
        row = report.line_ids
        self.assertEqual(len(row), 1)
        self.assertAlmostEqual(row.quantity, 10)
        self.assertAlmostEqual(row.revenue, 180_000)
        self.assertEqual(row.cost_status, 'planned')
        self.assertAlmostEqual(row.cogs_actual, 10 * lot.l10n_ua_unit_cost, places=0)
        self.assertAlmostEqual(row.delivery_cost, 3_000)
        self.assertEqual(row.term_days, 30)
        self.assertAlmostEqual(row.financing_cost, 180_000 * 0.16 * 30 / 365, places=2)
        self.assertAlmostEqual(row.target_margin, 20.0)
