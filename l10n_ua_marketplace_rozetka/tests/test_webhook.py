from unittest.mock import patch

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestRozetkaWebhook(TransactionCase):
    """Обробник вебхука Rozetka (#811): невідома подія — типовий шлях."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.backend = cls.env['marketplace.backend'].create({
            'name': 'Test Rozetka webhook',
            'marketplace_type': 'rozetka',
        })

    def test_order_created_imports(self):
        Backend = type(self.backend)
        with patch.object(Backend, '_import_single_order') as imp:
            res = self.backend._process_webhook(
                {'event': 'order.created', 'data': {'id': 9201}})
        self.assertTrue(res)
        imp.assert_called_once_with({'id': 9201})

    def test_unknown_event_falls_back(self):
        Backend = type(self.backend)
        with patch.object(Backend, '_import_single_order') as imp:
            res = self.backend._process_webhook(
                {'event': 'product.updated', 'data': {'id': 9202}})
        self.assertFalse(res)
        imp.assert_not_called()

    def test_no_data_falls_back(self):
        self.assertFalse(self.backend._process_webhook({'event': 'order.created'}))

    def test_status_changed_unknown_order_falls_back(self):
        self.assertFalse(self.backend._process_webhook(
            {'event': 'order.status_changed', 'data': {'id': 9203}}))
