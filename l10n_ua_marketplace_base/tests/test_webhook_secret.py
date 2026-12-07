import base64
import hashlib
import hmac
import json
from types import SimpleNamespace
from unittest.mock import patch

from odoo.tests import HttpCase, tagged

from odoo.addons.l10n_ua_marketplace_base.controllers.main import (
    MarketplaceFeedController,
    MarketplaceWebhookController,
)

SECRET = 'test-marketplace-secret'
CONTROLLER_LOGGER = 'odoo.addons.l10n_ua_marketplace_base.controllers.main'


@tagged('post_install', '-at_install')
class TestMarketplaceWebhookSecret(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.backend = cls.env['marketplace.backend'].create({
            'name': 'Test webhook backend',
            'marketplace_type': 'prom',
            'webhook_enabled': True,
            'webhook_secret': SECRET,
        })
        cls.url = f'/marketplace/webhook/{cls.backend.id}'
        cls.body = json.dumps({
            'jsonrpc': '2.0', 'method': 'call', 'id': 1,
            'params': {'event': 'ping'},
        }).encode()

    def _post(self, signature=None):
        headers = {'Content-Type': 'application/json'}
        if signature is not None:
            headers['X-Webhook-Signature'] = signature
        return self.url_open(self.url, data=self.body, headers=headers)

    def _sign(self, secret, body=None):
        return hmac.new(secret.encode(), body or self.body, hashlib.sha256).hexdigest()

    def test_no_secret_configured_rejected(self):
        self.backend.webhook_secret = False
        resp = self._post(self._sign(SECRET))
        self.assertEqual(resp.status_code, 403)

    def test_blank_secret_rejected(self):
        """Порожній секрет — це не «перевірку вимкнено»."""
        for blank in ('', '   '):
            self.backend.webhook_secret = blank
            # підпис, обчислений з тим самим порожнім ключем, теж не пройде
            resp = self._post(self._sign(blank))
            self.assertEqual(resp.status_code, 403, repr(blank))

    def test_missing_signature_rejected(self):
        resp = self._post()
        self.assertEqual(resp.status_code, 403)

    def test_wrong_secret_rejected(self):
        resp = self._post(self._sign('other-secret'))
        self.assertEqual(resp.status_code, 403)

    def test_non_ascii_signature_rejected(self):
        resp = self._post('підпис'.encode('utf-8'))
        self.assertEqual(resp.status_code, 403)

    def test_tampered_body_rejected(self):
        tampered = self.body.replace(b'ping', b'pong')
        resp = self.url_open(self.url, data=tampered, headers={
            'Content-Type': 'application/json',
            'X-Webhook-Signature': self._sign(SECRET),
        })
        self.assertEqual(resp.status_code, 403)

    def test_valid_secret_accepted(self):
        resp = self._post(self._sign(SECRET))
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertNotIn('error', payload)
        self.assertTrue(payload['result'].get('success'), payload)

    # --- #773: тип події з конверта jsonrpc ---

    def _post_signed(self, body):
        return self.url_open(self.url, data=body, headers={
            'Content-Type': 'application/json',
            'X-Webhook-Signature': self._sign(SECRET, body),
        })

    def _post_event(self, body):
        """Підписаний вебхук; обробник майданчика нічого не зробив, імпорт замовлень замокано.

        Обробник майданчика мокаємо на класі моделі з реєстру (з усіма
        перевизначеннями prom/rozetka), щоб результат не залежав від набору модулів.
        """
        backend_cls = type(self.env['marketplace.backend'])
        with patch.object(backend_cls, '_process_webhook', return_value=False), \
                patch.object(MarketplaceWebhookController, '_process_new_order',
                             return_value={'orders_imported': 3}) as new_order:
            resp = self._post_signed(body)
        return resp, new_order

    def _assert_new_order_processed(self, resp, new_order, expected):
        self.assertEqual(resp.status_code, 200)
        result = resp.json()['result']
        self.assertEqual(result, {'success': True, 'result': {'orders_imported': 3}})
        new_order.assert_called_once()
        self.assertEqual(new_order.call_args.args[1], expected)

    def test_jsonrpc_envelope_event_recognized(self):
        params = {'event': 'order.created', 'order_id': 42}
        body = json.dumps({
            'jsonrpc': '2.0', 'method': 'call', 'id': 1, 'params': params,
        }).encode()
        self._assert_new_order_processed(*self._post_event(body), params)

    def test_plain_json_body_event_recognized(self):
        payload = {'event': 'order.created', 'order_id': 42}
        body = json.dumps(payload).encode()
        self._assert_new_order_processed(*self._post_event(body), payload)

    def test_payload_unwrap(self):
        unwrap = MarketplaceWebhookController._payload
        self.assertEqual(unwrap({'jsonrpc': '2.0', 'params': {'event': 'x'}}), {'event': 'x'})
        # params без jsonrpc — це вже тіло майданчика, не конверт
        self.assertEqual(unwrap({'params': {'a': 1}, 'event': 'y'}),
                         {'params': {'a': 1}, 'event': 'y'})
        self.assertEqual(unwrap([1, 2]), {})
        self.assertEqual(unwrap(None), {})

    # --- #811: спершу обробник майданчика на моделі, далі типовий шлях ---

    def test_marketplace_handler_called_first(self):
        params = {'event': 'order.created', 'data': {'id': 55}}
        body = json.dumps({
            'jsonrpc': '2.0', 'method': 'call', 'id': 1, 'params': params,
        }).encode()
        backend_cls = type(self.env['marketplace.backend'])
        with patch.object(backend_cls, '_process_webhook', return_value=True) as model_hook, \
                patch.object(MarketplaceWebhookController, '_process_webhook') as ctrl_hook:
            resp = self._post_signed(body)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['result'], {'success': True, 'result': True})
        model_hook.assert_called_once()
        # обробник отримує вже розгорнуті params (#773)
        self.assertEqual(model_hook.call_args.args[0], params)
        ctrl_hook.assert_not_called()

    def test_base_model_handler_falls_back(self):
        """Майданчик без власного обробника — False, контролер іде типовим шляхом."""
        self.backend.marketplace_type = 'allo'
        self.assertFalse(self.backend._process_webhook({'event': 'ping'}))

    # --- #766: лог і відповідь без деталей ---

    def _post_failing(self, model_effect, controller_effect):
        """Підписаний вебхук, обидва обробники замокано явно."""
        body = json.dumps({
            'jsonrpc': '2.0', 'method': 'call', 'id': 1,
            'params': {'event': 'ping', 'phone': 'SECRET-PHONE'},
        }).encode()
        backend_cls = type(self.env['marketplace.backend'])
        with patch.object(backend_cls, '_process_webhook', **model_effect) as model_hook, \
                patch.object(MarketplaceWebhookController, '_process_webhook',
                             **controller_effect) as ctrl_hook, \
                self.assertLogs(CONTROLLER_LOGGER, level='INFO') as logs:
            resp = self._post_signed(body)
        return resp, logs, model_hook, ctrl_hook

    def test_error_in_marketplace_handler_not_leaked(self):
        resp, logs, model_hook, ctrl_hook = self._post_failing(
            {'side_effect': ValueError('SECRET-DETAIL')}, {'return_value': {}})
        model_hook.assert_called_once()
        ctrl_hook.assert_not_called()
        self._assert_not_leaked(resp, logs)

    def test_error_and_body_not_leaked(self):
        """Обробник майданчика нічого не зробив — виняток у типовому шляху."""
        resp, logs, model_hook, ctrl_hook = self._post_failing(
            {'return_value': False}, {'side_effect': ValueError('SECRET-DETAIL')})
        model_hook.assert_called_once()
        ctrl_hook.assert_called_once()
        self._assert_not_leaked(resp, logs)

    def _assert_not_leaked(self, resp, logs):
        self.assertEqual(resp.status_code, 200)
        result = resp.json()['result']
        self.assertEqual(result, {'error': 'Webhook processing failed'})
        self.assertNotIn('SECRET-DETAIL', resp.text)
        info = '\n'.join(r.getMessage() for r in logs.records if r.levelname == 'INFO')
        self.assertNotIn('SECRET-PHONE', info)
        self.assertIn('event: ping', info)


@tagged('post_install', '-at_install')
class TestMarketplaceFeedAuth(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.backend = cls.env['marketplace.backend'].create({
            'name': 'Test feed backend',
            'marketplace_type': 'prom',
            'feed_enabled': True,
            'feed_auth_enabled': True,
            'feed_auth_login': 'feed',
            'feed_auth_password': 'feed-pass',
        })
        cls.url = f'/marketplace/feed/{cls.backend.id}'

    def test_check_feed_auth(self):
        ctrl = MarketplaceFeedController()
        backend = self.backend.sudo()

        def auth(user, password, kind='basic'):
            return SimpleNamespace(type=kind, username=user, password=password)

        self.assertTrue(ctrl._check_feed_auth(backend, auth('feed', 'feed-pass')))
        self.assertFalse(ctrl._check_feed_auth(backend, auth('feed', 'wrong')))
        self.assertFalse(ctrl._check_feed_auth(backend, auth('other', 'feed-pass')))
        self.assertFalse(ctrl._check_feed_auth(backend, auth('feed', 'пароль')))
        self.assertFalse(ctrl._check_feed_auth(backend, auth('feed', 'feed-pass', 'bearer')))
        backend.feed_auth_password = False
        self.assertFalse(ctrl._check_feed_auth(backend, auth('feed', '')))

    def test_wrong_password_401(self):
        token = base64.b64encode(b'feed:wrong').decode()
        resp = self.url_open(self.url, headers={'Authorization': f'Basic {token}'})
        self.assertEqual(resp.status_code, 401)
