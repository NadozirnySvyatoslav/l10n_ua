from odoo.tests import tagged

from odoo.addons.l10n_ua_agro_elevator.tests.test_elevator import ElevatorCase


@tagged('post_install', '-at_install')
class TestFeedmillCost(ElevatorCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ton = cls.env.ref('uom.product_uom_ton')
        cls.soy = cls.env['product.product'].create({
            'name': 'Макуха соєва (тест)', 'is_storable': True, 'uom_id': ton.id,
            'categ_id': cls.categ.id, 'standard_price': 17330.0,
        })
        cls.feed = cls.env['product.product'].create({
            'name': 'Комбікорм (тест)', 'is_storable': True, 'tracking': 'lot', 'lot_valuated': True,
            'uom_id': ton.id, 'categ_id': cls.categ.id, 'list_price': 18000.0,
        })
        cls.bom = cls.env['mrp.bom'].create({
            'product_tmpl_id': cls.feed.product_tmpl_id.id,
            'product_qty': 1.0,
            'product_uom_id': ton.id,
            'l10n_ua_loss_norm': 0.5,
            'consumption': 'flexible',
            'bom_line_ids': [
                (0, 0, {'product_id': cls.wheat.id, 'product_qty': 0.5, 'product_uom_id': ton.id}),
                (0, 0, {'product_id': cls.soy.id, 'product_qty': 0.5, 'product_uom_id': ton.id}),
            ],
        })
        cls.env['stock.quant']._update_available_quantity(cls.soy, cls.stock, 100.0)
        cls.plan = cls.env['l10n_ua.cost.plan'].create({
            'name': 'План тест',
            'date_from': '2026-11-01',
            'date_to': '2026-12-31',
            'elevator_shipment_rate': 60.0,
            'main_material_id': cls.wheat.id,
            'product_line_ids': [(0, 0, {'product_id': cls.feed.id, 'bom_id': cls.bom.id, 'planned_qty': 100.0})],
            'item_ids': [
                (0, 0, {'name': 'Амортизація', 'behaviour': 'fixed', 'plan_amount': 50_000}),
                (0, 0, {'name': 'Електроенергія', 'behaviour': 'variable', 'plan_amount': 30_000}),
                (0, 0, {'name': 'Елеватор', 'cost_center': 'elevator', 'plan_amount': 10_000}),
            ],
            'price_ids': [
                (0, 0, {'product_id': cls.wheat.id, 'plan_price': 10_000}),
                (0, 0, {'product_id': cls.soy.id, 'plan_price': 17_330}),
            ],
        })

    def _produce(self, qty, wheat_qty, soy_qty):
        mo = self.env['mrp.production'].create({
            'product_id': self.feed.id,
            'bom_id': self.bom.id,
            'product_qty': qty,
            'location_src_id': self.stock.id,
        })
        mo.action_confirm()
        lot = self.env['stock.lot'].create({'name': 'КК-%s' % mo.id, 'product_id': self.feed.id})
        mo.lot_producing_ids = lot
        mo.qty_producing = qty
        mo._set_qty_producing()
        for move in mo.move_raw_ids:
            move.quantity = wheat_qty if move.product_id == self.wheat else soy_qty
            move.picked = True
        mo.button_mark_done()
        return mo, lot

    def test_plan_cost(self):
        line = self.plan.product_line_ids
        self.assertAlmostEqual(line.material_unit, 0.5 * 10_000 + 0.5 * 17_330)
        self.assertAlmostEqual(line.elevator_unit, 30.0)
        self.assertAlmostEqual(line.conversion_unit, 800.0)
        self.assertAlmostEqual(line.total_unit, 13_665 + 30 + 800)

    def test_plan_cost_small_norm_in_kg(self):
        """A norm of a few kg per tonne keeps its cost with 2 digits of the
        product unit precision."""
        self.env['decimal.precision'].search([('name', '=', 'Product Unit')]).digits = 2
        premix = self.env['product.product'].create({
            'name': 'Премікс (тест)', 'is_storable': True, 'uom_id': self.env.ref('uom.product_uom_ton').id,
            'categ_id': self.categ.id, 'standard_price': 60_000.0,
        })
        self.bom.write({'bom_line_ids': [(0, 0, {
            'product_id': premix.id, 'product_qty': 1.65,
            'product_uom_id': self.env.ref('uom.product_uom_kgm').id})]})
        line = self.plan.product_line_ids
        line.invalidate_recordset()
        self.plan.write({'price_ids': [(0, 0, {'product_id': premix.id, 'plan_price': 60_000})]})
        self.assertAlmostEqual(line.material_unit, 13_665 + 99.0)

    def test_actual_qty_in_component_uom(self):
        """Norms in kg: the norm, the consumption and the deviation of the
        component are all in its own unit."""
        self._receive(self._purchase(100, 10_000), 100)
        self.plan.action_approve()
        self.bom.bom_line_ids.write({'product_uom_id': self.env.ref('uom.product_uom_kgm').id, 'product_qty': 500})
        mo, _lot = self._produce(50, 25_500, 25_000)
        wheat_move = mo.move_raw_ids.filtered(lambda m: m.product_id == self.wheat)
        self.assertAlmostEqual(wheat_move.l10n_ua_standard_qty, 25.0)
        self.assertAlmostEqual(wheat_move.l10n_ua_actual_qty, 25.5)
        self.assertAlmostEqual(wheat_move.l10n_ua_qty_deviation, 0.5)

    def test_production_closing_and_scenarios(self):
        self._receive(self._purchase(100, 10_000), 100)   # 10 595 per t
        self.plan.action_approve()
        self.assertAlmostEqual(self.feed.l10n_ua_planned_cost, 14_495)
        mo, lot = self._produce(50, 25.5, 25.0)
        self.assertEqual(mo.state, 'done')
        self.assertAlmostEqual(mo.extra_cost, 830.0)
        expected = 25.5 * 10_595 + 25 * 17_330 + 830 * 50
        self.assertAlmostEqual(mo.l10n_ua_finished_value, expected, places=0)
        self.assertAlmostEqual(lot.total_value, expected, places=0)
        self.assertEqual(lot.l10n_ua_cost_status, 'planned')
        self.assertEqual(lot.l10n_ua_grain_supplier_ids, self.vendor)

        wheat_move = mo.move_raw_ids.filtered(lambda m: m.product_id == self.wheat)
        self.assertAlmostEqual(wheat_move.l10n_ua_standard_qty, 25.0)
        self.assertAlmostEqual(wheat_move.l10n_ua_qty_deviation, 0.5)
        self.assertAlmostEqual(wheat_move.l10n_ua_usage_variance, 0.5 * 10_000)
        self.assertAlmostEqual(wheat_move.l10n_ua_price_variance, 25.5 * 595, places=0)
        self.assertFalse(wheat_move.l10n_ua_within_norm)

        items = self.plan.item_ids
        items[0].actual_amount = 55_000
        items[1].actual_amount = 33_000
        items[2].actual_amount = 12_000
        closing = self.env['l10n_ua.cost.closing'].create({'plan_id': self.plan.id})
        closing.action_compute()
        line = closing.line_ids
        self.assertAlmostEqual(line.actual_qty, 50)
        self.assertAlmostEqual(line.conversion_applied, 40_000)
        self.assertAlmostEqual(line.actual_conversion, 88_000)
        self.assertAlmostEqual(line.volume_variance, 25_000)
        self.assertAlmostEqual(line.spending_variance, 23_000)
        self.assertAlmostEqual(line.price_variance + line.usage_variance,
                               mo.l10n_ua_material_actual - (25 * 10_000 + 25 * 17_330), places=0)
        self.assertAlmostEqual(line.variance_stock, 48_000)
        self.assertAlmostEqual(line.actual_unit, (mo.l10n_ua_material_actual + 88_000 + 1_500) / 50, places=2)
        closing.action_post()
        self.assertEqual(closing.state, 'posted')
        self.assertEqual(self.plan.state, 'closed')
        lot.invalidate_recordset()
        self.assertAlmostEqual(lot.total_value, expected + 48_000, places=0)
        self.assertEqual(lot.l10n_ua_cost_status, 'actual')
        self.assertAlmostEqual(lot.l10n_ua_actual_unit_cost, (expected + 48_000) / 50, places=2)

        scenario = self.env['l10n_ua.cost.scenario'].create({
            'name': 'Пшениця +15%',
            'plan_id': self.plan.id,
            'change_ids': [(0, 0, {'change_type': 'material', 'product_id': self.wheat.id, 'percent': 15})],
        })
        scenario.action_compute()
        self.assertAlmostEqual(scenario.result_ids.cost_diff, 750.0)
        self.assertAlmostEqual(scenario.result_ids.base_margin, 100 * (18_000 - 14_495) / 18_000, places=2)
        new_plan = self.env['l10n_ua.cost.plan'].browse(scenario.action_apply_as_plan()['res_id'])
        self.assertAlmostEqual(new_plan.product_line_ids.total_unit, 14_495 + 750)

        electricity = self.env['l10n_ua.cost.scenario'].create({
            'name': 'Електроенергія +20%',
            'plan_id': self.plan.id,
            'change_ids': [(0, 0, {'change_type': 'item', 'item_id': items[1].id, 'percent': 20})],
        })
        electricity.action_compute()
        self.assertAlmostEqual(electricity.result_ids.cost_diff, 60.0)

    def test_sensitivity(self):
        self._receive(self._purchase(100, 10_000), 100)
        wizard = self.env['l10n_ua.cost.sensitivity'].create({
            'plan_id': self.plan.id, 'prices': '9000, 12000',
        })
        wizard.action_compute()
        self.assertAlmostEqual(wizard.need_qty, 50.0)
        self.assertAlmostEqual(wizard.stock_cost, 10_595, places=2)
        line = wizard.line_ids.filtered(lambda l: l.market_price == 12_000)
        self.assertAlmostEqual(line.economic_unit, 0.5 * 12_000 + 0.5 * 17_330 + 830)
        # stock covers the whole need: expected cost does not depend on the market
        self.assertAlmostEqual(line.expected_unit, 0.5 * 10_595 + 0.5 * 17_330 + 830, places=2)
        self.assertAlmostEqual(line.recommended_price, line.economic_unit / 0.8, places=2)

    def test_closing_posts_expense_accounts_to_wip(self):
        """With the expense accounts closed, the item turnover goes Dt 23 Ct 91
        and the account of the item is left at zero for the period."""
        company = self.env.company
        acc91 = self.env['account.account'].create({
            'code': '910999', 'name': 'Загальновиробничі (тест)', 'account_type': 'expense',
            'company_ids': [(6, 0, company.ids)]})
        wip = self.env['account.account'].create({
            'code': '231999', 'name': 'Виробництво (тест)', 'account_type': 'asset_current',
            'company_ids': [(6, 0, company.ids)]})
        payable = self.env['account.account'].create({
            'code': '631999', 'name': 'Постачальники (тест)', 'account_type': 'liability_current',
            'company_ids': [(6, 0, company.ids)]})
        self.plan.item_ids[0].account_ids = acc91
        journal = self.env['account.journal'].create({'name': 'Закриття (тест)', 'code': 'ZKT', 'type': 'general'})
        self.env['account.move'].create({
            'journal_id': journal.id, 'date': '2026-11-30',
            'line_ids': [(0, 0, {'account_id': acc91.id, 'name': 'Амортизація', 'debit': 55_000}),
                         (0, 0, {'account_id': payable.id, 'name': 'Амортизація', 'credit': 55_000})],
        }).action_post()
        closing = self.env['l10n_ua.cost.closing'].create({'plan_id': self.plan.id})
        self.assertEqual(closing.journal_id.type, 'general')
        self.assertTrue(closing.variance_account_id.code.startswith('23'))
        closing.write({'journal_id': journal.id, 'variance_account_id': wip.id, 'close_expense_accounts': True})
        closing.action_post()
        self.assertEqual(closing.move_id.state, 'posted')
        balance = sum(self.env['account.move.line'].search(
            [('account_id', '=', acc91.id), ('parent_state', '=', 'posted')]).mapped('balance'))
        self.assertAlmostEqual(balance, 0.0)
        wip_debit = sum(closing.move_id.line_ids.filtered(
            lambda l: l.account_id == wip and 'Амортизація' in l.name).mapped('debit'))
        self.assertAlmostEqual(wip_debit, 55_000)
