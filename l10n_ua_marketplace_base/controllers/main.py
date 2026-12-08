import base64
import hashlib
import hmac
import json
import logging

import werkzeug.exceptions

from odoo import http, _
from odoo.http import request, Response

_logger = logging.getLogger(__name__)


class MarketplaceFeedController(http.Controller):
    """Controller for marketplace product feeds."""

    @http.route('/marketplace/feed/<int:backend_id>', type='http', auth='public', methods=['GET'])
    def get_feed(self, backend_id, **kwargs):
        """Return product feed for marketplace."""
        backend = request.env['marketplace.backend'].sudo().browse(backend_id)

        if not backend.exists():
            return Response('Backend not found', status=404)

        if not backend.feed_enabled:
            return Response('Feed disabled', status=403)

        # Check authentication if enabled
        if backend.feed_auth_enabled:
            auth = request.httprequest.authorization
            if not auth or not self._check_feed_auth(backend, auth):
                return Response(
                    'Unauthorized',
                    status=401,
                    headers={'WWW-Authenticate': 'Basic realm="Marketplace Feed"'}
                )

        try:
            feed_content = backend._generate_feed()
            content_type = 'application/xml; charset=utf-8'

            return Response(
                feed_content,
                content_type=content_type,
                headers={
                    'Content-Disposition': f'inline; filename="{backend.code}_feed.xml"',
                    'Cache-Control': 'no-cache, no-store, must-revalidate',
                }
            )
        except Exception:
            # #766: деталі помилки — лише в лог, не у відповідь.
            _logger.exception("Error generating feed for backend %s", backend_id)
            return Response('Error generating feed', status=500)

    @http.route('/marketplace/feed/<int:backend_id>/yml', type='http', auth='public', methods=['GET'])
    def get_feed_yml(self, backend_id, **kwargs):
        """Return YML feed explicitly."""
        kwargs['format'] = 'yml'
        return self.get_feed(backend_id, **kwargs)

    @http.route('/marketplace/feed/<int:backend_id>/xml', type='http', auth='public', methods=['GET'])
    def get_feed_xml(self, backend_id, **kwargs):
        """Return XML feed explicitly."""
        kwargs['format'] = 'xml'
        return self.get_feed(backend_id, **kwargs)

    def _check_feed_auth(self, backend, auth):
        """Check Basic Auth credentials for feed access."""
        if auth.type != 'basic':
            return False
        # #766: порівняння за сталий час; порожній пароль на бекенді — відмова.
        login = backend.feed_auth_login or ''
        password = backend.feed_auth_password or ''
        if not password:
            return False
        login_ok = hmac.compare_digest((auth.username or '').encode('utf-8'), login.encode('utf-8'))
        password_ok = hmac.compare_digest((auth.password or '').encode('utf-8'),
                                          password.encode('utf-8'))
        return login_ok and password_ok


class MarketplaceWebhookController(http.Controller):
    """Controller for marketplace webhooks."""

    @http.route('/marketplace/webhook/<int:backend_id>', type='jsonrpc', auth='public',  # nosemgrep: odoo-csrf-disabled -- вебхук, HMAC-підпис перевіряється в _verify_signature
                methods=['POST'], csrf=False)
    def webhook(self, backend_id, **kwargs):
        """Handle webhook from marketplace."""
        # Публічний webhook: бекенд потрібен для перевірки підпису, назовні не віддається.
        # sudo-ok: читаємо бекенд лише для перевірки підпису
        backend = request.env['marketplace.backend'].sudo().browse(backend_id)

        if not backend.exists():
            return {'error': 'Backend not found'}

        if not backend.webhook_enabled:
            return {'error': 'Webhook disabled'}

        # Підпис обов'язковий: без секрету або з хибним підписом — 403.
        # abort(Response) оминає handle_error jsonrpc і дає справжній HTTP 403.
        if not self._verify_signature(backend, request):
            _logger.warning("Webhook rejected for backend %s: signature check failed", backend_id)
            werkzeug.exceptions.abort(Response('Forbidden', status=403))

        # Get request data (request.jsonrequest прибрали ще в Odoo 17)
        try:
            data = request.get_json_data()
        except Exception:
            data = kwargs or {}
        # #773: get_json_data() повертає весь конверт jsonrpc — подія лежить у params.
        data = self._payload(data)

        # #766: тіло вебхука (дані покупця) у лог не пишемо — лише тип події.
        _logger.info("Webhook received for backend %s, event: %s",
                     backend_id, self._event_type(data))

        try:
            # Спершу — обробник конкретного майданчика, далі типовий шлях
            result = backend._process_webhook(data, request.httprequest.headers)
            if not result:
                result = self._process_webhook(backend, data)
            return {'success': True, 'result': result}
        except Exception:
            # #766: деталі — лише в лог; назовні загальна помилка без str(e).
            _logger.exception("Error processing webhook for backend %s", backend_id)
            return {'error': 'Webhook processing failed'}

    @staticmethod
    def _payload(data):
        """Корисне навантаження вебхука.

        Конверт jsonrpc ({"jsonrpc": "2.0", "params": {...}}) розгортаємо до
        ``params``; звичайне JSON-тіло повертаємо як є; не-dict — порожній dict.
        """
        if not isinstance(data, dict):
            return {}
        if 'jsonrpc' in data and isinstance(data.get('params'), dict):
            return data['params']
        return data

    @staticmethod
    def _event_type(data):
        """Тип події для лога."""
        data = MarketplaceWebhookController._payload(data)
        if not isinstance(data, dict):
            return None
        event = data.get('event') or data.get('type') or data.get('action')
        return str(event)[:64] if event else None

    def _verify_signature(self, backend, req):
        """Verify webhook signature using HMAC.

        Fail-closed: якщо секрет не задано (або порожній), запит відхиляється.
        """
        secret = backend.webhook_secret or ''
        if not secret.strip():
            return False

        signature_header = req.httprequest.headers.get('X-Webhook-Signature')
        if not signature_header:
            signature_header = req.httprequest.headers.get('X-Signature')

        if not signature_header:
            return False

        # Get raw body
        body = req.httprequest.data

        # Calculate expected signature
        expected = hmac.new(
            secret.encode('utf-8'),
            body or b'',
            hashlib.sha256
        ).hexdigest()

        # Compare signatures (bytes: compare_digest не приймає не-ASCII str)
        return hmac.compare_digest(signature_header.encode('utf-8'), expected.encode('ascii'))

    def _process_webhook(self, backend, data):
        """Process webhook data. Override in specific marketplace modules."""
        event_type = data.get('event') or data.get('type') or data.get('action')

        if event_type in ('order.created', 'order.new', 'new_order'):
            return self._process_new_order(backend, data)
        elif event_type in ('order.updated', 'order.status_changed', 'status_change'):
            return self._process_order_update(backend, data)
        else:
            _logger.info("Unknown webhook event type: %s", str(event_type)[:64])
            return {'event': event_type, 'processed': False}

    def _process_new_order(self, backend, data):
        """Process new order webhook."""
        # Trigger immediate order import
        try:
            count = backend._import_orders()
            return {'orders_imported': count}
        except Exception:
            # #766: без str(e) у тексті; стек — у _logger.exception
            _logger.exception("Error importing orders from webhook for backend %s", backend.id)
            raise

    def _process_order_update(self, backend, data):
        """Process order status update webhook."""
        order_id = data.get('order_id') or data.get('external_id')
        new_status = data.get('status') or data.get('new_status')

        if not order_id:
            return {'error': 'No order_id in webhook data'}

        order = request.env['marketplace.order'].sudo().search([
            ('backend_id', '=', backend.id),
            ('external_id', '=', str(order_id)),
        ], limit=1)

        if order:
            order.write({
                'marketplace_state': new_status,
            })
            return {'order_id': order_id, 'status_updated': True}
        else:
            return {'order_id': order_id, 'error': 'Order not found'}


class MarketplacePublicController(http.Controller):
    """Public pages for marketplace integration."""

    @http.route('/marketplace/status', type='http', auth='public', methods=['GET'])
    def status(self, **kwargs):
        """Health check endpoint."""
        return Response(
            json.dumps({'status': 'ok', 'service': 'marketplace'}),
            content_type='application/json'
        )
