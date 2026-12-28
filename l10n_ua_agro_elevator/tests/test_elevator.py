from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import Form, tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class ElevatorCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.l10n_ua_elevator_base_moisture = 14.0
        ton = cls.env.ref('uom.product_uom_ton')
        cls.categ = cls.env['product.category'].create({
            'name': 'Зерно (тест)',
            'property_cost_method': 'average',
        })
        cls.wheat = cls.env['product.product'].create({
            'name': 'Пшениця (тест)',
            'is_storable': True,
            'tracking': 'lot',
            'lot_valuated': True,
            'uom_id': ton.id,
            'categ_id': cls.categ.id,
            'l10n_ua_is_grain': True,
        })
        cls.waste = cls.env['product.product'].create({
            'name': 'Відходи очищення (тест)',
            'is_storable': True,
            'uom_id': ton.id,
            'categ_id': cls.categ.id,
            'standard_price': 3000.0,
        })
        cls.company.l10n_ua_elevator_waste_product_id = cls.waste
        cls.stock = cls.env['stock.warehouse'].search([('company_id', '=', cls.company.id)], limit=1).lot_stock_id
        cls.silo = cls.env['stock.location'].create({'name': 'Силос 1', 'location_id': cls.stock.id})
        cls.company.l10n_ua_elevator_location_id = cls.stock
        cls.vendor = cls.env['res.partner'].create({'name': 'Постачальник 7'})
        Tariff = cls.env['l10n_ua.elevator.tariff']
        date = fields.Date.to_date('2026-01-01')
        for operation, rate in (('delivery', 450), ('acceptance', 120), ('laboratory', 25),
                                ('cleaning', 90), ('drying', 70), ('storage', 70)):
            Tariff.create({'operation': operation, 'rate': rate, 'date_from': date})

    def _purchase(self, qty, price):
        po = self.env['purchase.order'].create({
            'partner_id': self.vendor.id,
            'order_line': [(0, 0, {'product_id': self.wheat.id, 'product_qty': qty, 'price_unit': price})],
        })
        po.button_confirm()
        return po

    def _receive(self, po, net, moisture=14.0, impurity=0.0, date='2026-11-03 08:00:00'):
        receipt = self.env['l10n_ua.elevator.receipt'].create({
            'purchase_id': po.id,
            'partner_id': self.vendor.id,
            'product_id': self.wheat.id,
            'harvest_year': 2026,
            'gross_weight': net + 15.0,
            'tare_weight': 15.0,
            'moisture': moisture,
            'impurity': impurity,
            'lab_state': 'approved',
            'location_dest_id': self.silo.id,
            'date': date,
        })
        receipt.action_receive()
        return receipt


class TestElevatorReceipt(ElevatorCase):

    def test_receipt_value_includes_acceptance_costs(self):
        po = self._purchase(1000, 10400)
        receipt = self._receive(po, 1000, moisture=15.8, impurity=3.0)
        self.assertEqual(receipt.state, 'done')
        lot = receipt.lot_id
        self.assertEqual(lot.l10n_ua_harvest_year, 2026)
        self.assertEqual(lot.l10n_ua_supplier_id, self.vendor)
        self.assertAlmostEqual(lot.product_qty, 1000)
        # 10 400 000 + (450 + 120 + 25) × 1000
        self.assertAlmostEqual(receipt.move_id.value, 10_995_000, places=2)
        self.assertAlmostEqual(lot.total_value, 10_995_000, places=2)
        self.assertAlmostEqual(lot.avg_cost, 10_995, places=2)
        self.assertEqual(len(receipt.cost_ids), 3)

    def test_partial_receipt_leaves_backorder(self):
        po = self._purchase(1000, 10400)
        self._receive(po, 400)
        self.assertAlmostEqual(po.order_line.qty_received, 400)
        self._receive(po, 600, date='2026-11-04 08:00:00')
        self.assertAlmostEqual(po.order_line.qty_received, 1000)

    def test_without_delivery(self):
        po = self._purchase(100, 10000)
        receipt = self.env['l10n_ua.elevator.receipt'].create({
            'purchase_id': po.id, 'partner_id': self.vendor.id, 'product_id': self.wheat.id,
            'harvest_year': 2026, 'gross_weight': 100, 'tare_weight': 0,
            'location_dest_id': self.silo.id, 'with_delivery': False, 'lab_state': 'approved',
        })
        receipt.action_receive()
        self.assertAlmostEqual(receipt.lot_id.total_value, 100 * (10000 + 120 + 25), places=2)


class TestElevatorProcessing(ElevatorCase):

    def test_key_example_supplier_7(self):
        """Clean 3% and dry 15.8% → 14%: the batch keeps its value less the
        return waste, plus the cleaning and drying charges."""
        po = self._purchase(1000, 10400)
        lot = self._receive(po, 1000, moisture=15.8, impurity=3.0).lot_id
        processing = self.env['l10n_ua.elevator.processing'].create({
            'lot_id': lot.id,
            'location_id': self.silo.id,
            'location_dest_id': self.silo.id,
            'qty_before': 1000,
            'do_cleaning': True,
            'cleaning_loss_pct': 3.0,
            'do_drying': True,
            'moisture_before': 15.8,
            'moisture_after': 14.0,
            'waste_product_id': self.waste.id,
            'waste_price': 3000,
            'date': '2026-11-05 10:00:00',
        })
        self.assertAlmostEqual(processing.waste_qty, 30.0)
        self.assertAlmostEqual(processing.qty_after_cleaning, 970.0)
        self.assertAlmostEqual(processing.shrink_qty, 20.30, places=2)
        self.assertAlmostEqual(processing.cleaning_cost, 90_000)
        self.assertAlmostEqual(processing.drying_cost, 122_220)
        processing.action_done()
        self.assertEqual(processing.state, 'done')
        expected = 10_995_000 - 90_000 + 90_000 + 122_220
        self.assertAlmostEqual(lot.product_qty, 949.70, places=2)
        self.assertAlmostEqual(lot.total_value, expected, places=0)
        self.assertAlmostEqual(processing.value_after, expected, places=0)
        self.assertAlmostEqual(self.waste.qty_available, 30.0)
        waste_move = processing.waste_move_id
        self.assertAlmostEqual(waste_move.value, 90_000)
        self.assertEqual(lot.l10n_ua_moisture, 14.0)
        operations = set(lot.l10n_ua_cost_ids.mapped('operation'))
        self.assertEqual(operations, {'delivery', 'acceptance', 'laboratory', 'cleaning', 'drying'})

    def test_storage_raises_batch_cost(self):
        po = self._purchase(1000, 10000)
        lot = self._receive(po, 1000).lot_id
        before = lot.total_value
        storage = self.env['l10n_ua.elevator.storage'].create({
            'date': '2026-11-30', 'location_id': self.stock.id,
        })
        storage.action_compute()
        self.assertEqual(storage.line_ids.lot_id, lot)
        self.assertAlmostEqual(storage.amount_total, 70_000)
        storage.action_done()
        lot.invalidate_recordset()
        self.assertAlmostEqual(lot.total_value, before + 70_000, places=0)


class TestMixedSilo(ElevatorCase):

    def test_proportional_removal(self):
        self.silo.removal_strategy_id = self.env.ref('l10n_ua_agro_elevator.removal_proportional')
        lot_old = self._receive(self._purchase(3000, 5500), 3000).lot_id
        lot_new = self._receive(self._purchase(1000, 10000), 1000, date='2026-11-04 08:00:00').lot_id
        production = self.env['stock.location'].search(
            [('usage', '=', 'production'), ('company_id', '=', self.company.id)], limit=1)
        move = self.env['stock.move'].create({
            'product_id': self.wheat.id,
            'product_uom_qty': 400,
            'product_uom': self.wheat.uom_id.id,
            'location_id': self.silo.id,
            'location_dest_id': production.id,
        })
        move._action_confirm()
        move._action_assign()
        reserved = {ml.lot_id: ml.quantity for ml in move.move_line_ids}
        self.assertAlmostEqual(reserved[lot_old], 300)
        self.assertAlmostEqual(reserved[lot_new], 100)
        move.picked = True
        move._action_done()
        # 300 t × 5 500+595 and 100 t × 10 000+595
        self.assertAlmostEqual(move.value, 300 * 6095 + 100 * 10595, places=0)

        # Each harvest is charged at the cost of its own lots, not at the blend
        lot_old.l10n_ua_harvest_year = 2025
        report = self.env['l10n_ua.harvest.year.report'].create({
            'product_id': self.wheat.id, 'date_from': '2026-11-01', 'date_to': fields.Date.today(),
        })
        report.action_compute()
        by_year = {line.harvest_year: line for line in report.line_ids}
        self.assertAlmostEqual(by_year[2025].consumed_qty, 300)
        self.assertAlmostEqual(by_year[2025].consumed_value, 300 * 6095, places=0)
        self.assertAlmostEqual(by_year[2026].consumed_value, 100 * 10595, places=0)
        self.assertAlmostEqual(by_year[2025].stock_qty, 2700)


class TestQualityBlock(ElevatorCase):

    def test_pending_lot_is_not_reserved_nor_consumed(self):
        self.wheat.l10n_ua_lot_quality_check = True
        po = self._purchase(100, 10000)
        receipt = self.env['l10n_ua.elevator.receipt'].create({
            'purchase_id': po.id, 'partner_id': self.vendor.id, 'product_id': self.wheat.id,
            'harvest_year': 2026, 'gross_weight': 100, 'tare_weight': 0,
            'location_dest_id': self.silo.id,
        })
        receipt.action_receive()
        lot = receipt.lot_id
        self.assertEqual(lot.l10n_ua_quality_state, 'pending')
        customer = self.env.ref('stock.stock_location_customers')
        move = self.env['stock.move'].create({
            'product_id': self.wheat.id, 'product_uom_qty': 10, 'product_uom': self.wheat.uom_id.id,
            'location_id': self.silo.id, 'location_dest_id': customer.id,
        })
        move._action_confirm()
        move._action_assign()
        self.assertFalse(move.move_line_ids)
        self.env['stock.move.line'].create({
            'move_id': move.id, 'product_id': self.wheat.id, 'lot_id': lot.id, 'quantity': 10,
            'location_id': self.silo.id, 'location_dest_id': customer.id, 'picked': True,
        })
        with self.assertRaises(UserError):
            move._action_done()
        receipt.action_lab_approve()
        self.assertEqual(lot.l10n_ua_quality_state, 'approved')
        move._action_done()
        self.assertEqual(move.state, 'done')

    def test_blocked_lot_releases_its_reservation(self):
        self.wheat.l10n_ua_lot_quality_check = True
        lots = self.env['stock.lot']
        for qty in (60, 50):
            po = self._purchase(qty, 10000)
            receipt = self.env['l10n_ua.elevator.receipt'].create({
                'purchase_id': po.id, 'partner_id': self.vendor.id, 'product_id': self.wheat.id,
                'harvest_year': 2026, 'gross_weight': qty, 'tare_weight': 0,
                'location_dest_id': self.silo.id,
            })
            receipt.action_receive()
            receipt.action_lab_approve()
            lots |= receipt.lot_id
        customer = self.env.ref('stock.stock_location_customers')
        move = self.env['stock.move'].create({
            'product_id': self.wheat.id, 'product_uom_qty': 80, 'product_uom': self.wheat.uom_id.id,
            'location_id': self.silo.id, 'location_dest_id': customer.id,
        })
        move._action_confirm()
        move._action_assign()
        self.assertEqual(move.move_line_ids.lot_id, lots)
        lots[1].action_l10n_ua_quality_block()
        # the blocked lot is released and the move keeps what the other lot has
        self.assertEqual(move.move_line_ids.lot_id, lots[0])
        self.assertAlmostEqual(move.quantity, 60)
        self.assertEqual(move.state, 'partially_available')


class TestGrainDashboards(ElevatorCase):

    def _processed_lot(self):
        receipt = self._receive(self._purchase(1000, 10400), 1000, moisture=15.8, impurity=3.0)
        processing = self.env['l10n_ua.elevator.processing'].create({
            'lot_id': receipt.lot_id.id, 'date': '2026-11-05 08:00:00',
            'location_id': self.silo.id, 'location_dest_id': self.silo.id,
            'qty_before': 1000, 'moisture_before': 15.8, 'moisture_after': 14.0,
            'impurity_before': 3.0, 'impurity_after': 0.0,
            'do_cleaning': True, 'do_drying': True, 'waste_product_id': self.waste.id,
        })
        processing.action_done()
        return receipt, processing

    def test_supplier_report_key_example(self):
        receipt, processing = self._processed_lot()
        report = self.env['l10n_ua.grain.supplier.report'].create({
            'product_id': self.wheat.id, 'date_from': '2026-11-01', 'date_to': '2026-11-30'})
        report.action_compute()
        line = report.line_ids
        self.assertEqual(line.partner_id, self.vendor)
        self.assertAlmostEqual(line.net_qty, 1000)
        self.assertAlmostEqual(line.final_qty, processing.qty_after, places=3)
        self.assertAlmostEqual(line.total_amount, processing.value_after, places=2)
        self.assertAlmostEqual(line.unit_cost, processing.unit_cost_after, places=2)
        self.assertAlmostEqual(
            line.unit_price + line.unit_acceptance + line.unit_processing + line.unit_loss,
            line.unit_cost, places=1)
        self.assertIn(self.vendor.name, report.dashboard)
        self.assertEqual(line.action_open_receipts()['domain'], [('id', 'in', receipt.ids)])
        report.harvest_year = 2025
        report.action_compute()
        self.assertFalse(report.line_ids)
        self.assertFalse(report.dashboard)

    def test_harvest_report_opens_on_last_month_with_data(self):
        receipt, processing = self._processed_lot()
        production = self.env['stock.location'].search([
            ('usage', '=', 'production'), ('company_id', '=', self.company.id)], limit=1)
        move = self.env['stock.move'].create({
            'product_id': self.wheat.id, 'product_uom_qty': 100, 'product_uom': self.wheat.uom_id.id,
            'location_id': self.silo.id, 'location_dest_id': production.id,
        })
        move._action_confirm()
        move._action_assign()
        move.picked = True
        move._action_done()
        move._l10n_ua_set_date('2026-11-10 08:00:00')
        self.env['stock.move.line'].search([
            ('product_id.l10n_ua_is_grain', '=', True), ('product_id', '!=', self.wheat.id),
            ('date', '>', '2026-11-10 08:00:00')]).write({'date': '2026-01-01 08:00:00'})
        action = self.env['l10n_ua.harvest.year.report'].action_open_latest()
        report = self.env['l10n_ua.harvest.year.report'].browse(action['res_id'])
        self.assertEqual(report.product_id, self.wheat)
        self.assertEqual(fields.Date.to_string(report.date_from), '2026-11-01')
        self.assertEqual(fields.Date.to_string(report.date_to), '2026-11-30')
        line = report.line_ids
        self.assertAlmostEqual(line.opening_qty, 0)
        self.assertAlmostEqual(line.received_qty, processing.qty_after, places=3)
        self.assertAlmostEqual(line.consumed_qty, 100)
        self.assertAlmostEqual(line.opening_qty + line.received_qty - line.consumed_qty, line.stock_qty, places=3)
        self.assertIn(self.silo.name, report.dashboard)
        # A past period is not distorted by the later moves of the same lot
        report.write({'date_from': '2026-11-06', 'date_to': '2026-11-08'})
        report.action_compute()
        self.assertAlmostEqual(report.line_ids.opening_qty, processing.qty_after, places=3)
        self.assertAlmostEqual(report.line_ids.stock_qty, processing.qty_after, places=3)
        self.assertAlmostEqual(report.line_ids.consumed_qty, 0)
