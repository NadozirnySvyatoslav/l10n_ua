import json
import logging
import traceback

from odoo import _, http
from odoo.http import request

_logger = logging.getLogger(__name__)


class MonobankAcquiringWebhook(http.Controller):

    @http.route(
        '/l10n_ua_mono_acquiring/webhook',
        methods=['POST'],
        type='http',
        csrf=False,
        auth='public',
    )
    def mono_webhook(self):
        """Webhook Monobank Acquiring.

        Дані використовуються лише тоді, коли заголовок X-Sign — дійсний
        ECDSA-підпис тіла запиту ключем мерчанта журналу компанії, якій
        належить документ. Без підпису або з хибним підписом — 403.
        """
        ok = request.make_response('ok', [('Content-Type', 'text/plain')])
        body = request.httprequest.get_data()
        try:
            data = json.loads(body or b'{}')
        except ValueError:
            _logger.warning("Monobank webhook: malformed JSON")
            return request.make_response('bad request', status=400)
        if not isinstance(data, dict):
            return request.make_response('bad request', status=400)

        invoice_id = data.get('invoiceId')
        status = data.get('status')
        _logger.info("Monobank webhook: invoiceId=%s status=%s",
                     invoice_id, status)
        if not invoice_id or not isinstance(invoice_id, str):
            return ok

        # sudo-ok: публічний webhook; запис знаходимо лише для вибору ключа
        # перевірки підпису, змін до перевірки немає.
        record = request.env['sale.order'].sudo().search(
            [('mono_invoice_id', '=', invoice_id)], limit=1)
        if not record:
            # sudo-ok: те саме для рахунку.
            record = request.env['account.move'].sudo().search(
                [('mono_invoice_id', '=', invoice_id)], limit=1)
        if not record:
            _logger.warning("Monobank webhook: no order/invoice for "
                            "invoiceId=%s", invoice_id)
            return ok  # Не наш документ: Monobank нема чого повторювати.

        # sudo-ok: токени журналів читає лише сервер, назовні не віддаються.
        journals = request.env['account.journal'].sudo().search([
            ('type', '=', 'bank'),
            ('mono_acquiring_token', '!=', False),
            ('company_id', '=', record.company_id.id),
        ])
        x_sign = request.httprequest.headers.get('X-Sign')
        if not journals._mono_verify_webhook(body, x_sign):
            _logger.warning("Monobank webhook: invalid X-Sign for "
                            "invoiceId=%s", invoice_id)
            return request.make_response('forbidden', status=403)

        if status != 'success':
            return ok

        if record.mono_paid:
            _logger.info("Monobank webhook: invoiceId=%s already processed",
                         invoice_id)
            return ok

        # Сума й валюта мають збігатися з тим, що запитано в посиланні.
        paid = record._mono_check_paid_data(data)
        if paid is None:
            _logger.warning(
                "Monobank webhook: amount/currency mismatch for invoiceId=%s "
                "(got amount=%s finalAmount=%s ccy=%s, expected %s/%s)",
                invoice_id, data.get('amount'), data.get('finalAmount'),
                data.get('ccy'), record.mono_amount, record.mono_ccy)
            record.message_post(body=_(
                "Monobank: оплату за посиланням %(inv)s не зараховано — сума "
                "або валюта не збігаються із запитаними. Звірте з випискою.",
                inv=invoice_id))
            return ok

        try:
            with request.env.cr.savepoint():
                if record._name == 'sale.order':
                    self._process_sale_order(record, paid)
                else:
                    self._process_invoice(record, paid)
        except Exception:
            _logger.error("Monobank webhook error:\n%s", traceback.format_exc())
        return ok

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------

    @staticmethod
    def _register_payment(moves, amount, currency):
        """Зареєструвати оплату рівно на суму, яку підтвердив банк."""
        request.env['account.payment.register'].sudo().with_context(
            active_ids=moves.ids,
            active_model='account.move',
        ).create({
            'amount': amount,
            'currency_id': currency.id,
            'group_payment': True,
        })._create_payments()

    def _process_sale_order(self, order, paid):
        """Confirm order, create invoice, register payment."""
        _logger.info("Monobank webhook: processing sale.order %s", order.name)

        if order.state != 'sale':
            order.action_confirm()

        if order.invoice_status == 'to invoice':
            invoices = order._create_invoices()
            invoices.action_post()
        else:
            invoices = order.invoice_ids.filtered(
                lambda m: m.state == 'posted' and m.payment_state != 'paid')

        if invoices:
            self._register_payment(invoices, paid, order.currency_id)
            order.mono_paid = True
        else:
            _logger.warning(
                "Monobank webhook: no invoices to pay for %s", order.name)

    def _process_invoice(self, move, paid):
        """Register payment for existing posted invoice."""
        _logger.info("Monobank webhook: processing account.move %s", move.name)

        if move.state != 'posted':
            _logger.warning("Monobank webhook: invoice %s not posted", move.name)
            return

        if move.payment_state == 'paid':
            _logger.info(
                "Monobank webhook: invoice %s already paid", move.name)
            return

        self._register_payment(move, paid, move.currency_id)
        move.mono_paid = True
