from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPromWebhook(TransactionCase):
    """Обробник вебхука Prom (#811): тип події з event_type або event."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.backend = cls.env['marketplace.backend'].create({
            'name': 'Test Prom webhook',
            'marketplace_type': 'prom',
            'auto_create_sale_order': False,
        })

    def _orders(self, external_id):
        return self.env['marketplace.order'].search([
            ('backend_id', '=', self.backend.id),
            ('external_id', '=', external_id),
        ])

    def _order_data(self, external_id):
        return {'id': external_id, 'status': 'pending', 'products': []}

    def test_event_type_key_creates_order(self):
        res = self.backend._process_webhook(
            {'event_type': 'order_created', 'order': self._order_data(9101)})
        self.assertTrue(res)
        self.assertEqual(len(self._orders('9101')), 1)

    def test_event_key_creates_order(self):
        res = self.backend._process_webhook(
            {'event': 'order.created', 'data': self._order_data(9102)})
        self.assertTrue(res)
        self.assertEqual(len(self._orders('9102')), 1)

    def test_repeat_webhook_no_duplicate(self):
        payload = {'event': 'order.created', 'data': self._order_data(9103)}
        self.backend._process_webhook(payload)
        self.assertTrue(self.backend._process_webhook(payload))
        self.assertEqual(len(self._orders('9103')), 1)

    def test_unknown_event_falls_back(self):
        res = self.backend._process_webhook(
            {'event': 'product.updated', 'data': self._order_data(9104)})
        self.assertFalse(res)
        self.assertFalse(self._orders('9104'))

    def test_no_data_falls_back(self):
        self.assertFalse(self.backend._process_webhook({'event': 'order.created'}))

    def test_status_changed_unknown_order_falls_back(self):
        self.assertFalse(self.backend._process_webhook(
            {'event': 'order.status_changed', 'data': self._order_data(9105)}))
