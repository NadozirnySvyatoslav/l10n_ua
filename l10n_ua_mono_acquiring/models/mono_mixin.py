import base64
import io
import logging

import requests

from odoo import fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

MONO_INVOICE_URL = 'https://api.monobank.ua/api/merchant/invoice/create'
MONO_WEBHOOK_PATH = '/l10n_ua_mono_acquiring/webhook'


class MonoAcquiringMixin(models.AbstractModel):
    """Спільна логіка створення платіжного посилання Monobank Acquiring.

    Споживачі (sale.order, account.move) успадковують міксин і перевизначають
    суму/кошик/призначення платежу.
    """
    _name = 'l10n_ua.mono.acquiring.mixin'
    _description = 'Monobank Acquiring Mixin'

    mono_payment_link = fields.Char(
        string="Посилання Monobank",
        readonly=True,
        tracking=True,
    )
    mono_invoice_id = fields.Char(
        string="Monobank Invoice ID",
        readonly=True,
        copy=False,
    )
    # Що саме запитано в Monobank: з цим звіряється підписаний webhook.
    mono_amount = fields.Integer(
        string="Сума Monobank (мінімальні одиниці)",
        readonly=True,
        copy=False,
    )
    mono_ccy = fields.Integer(
        string="Валюта Monobank (ISO 4217)",
        readonly=True,
        copy=False,
    )
    mono_paid = fields.Boolean(
        string="Оплату Monobank зареєстровано",
        readonly=True,
        copy=False,
    )

    def _mono_reset_link_vals(self):
        return {
            'mono_payment_link': False,
            'mono_invoice_id': False,
            'mono_amount': 0,
            'mono_ccy': 0,
            'mono_paid': False,
        }

    @staticmethod
    def _mono_to_minor(amount, currency):
        return int(round(amount * 10 ** currency.decimal_places))

    # ------------------------------------------------------------------
    # QR / journal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _make_qr_data_uri(value):
        """QR-код як data:image/svg+xml;base64 URI."""
        if not value:
            return False
        try:
            import qrcode
            import qrcode.image.svg
            qr = qrcode.make(value, image_factory=qrcode.image.svg.SvgPathImage)
            buf = io.BytesIO()
            qr.save(buf)
            return ('data:image/svg+xml;base64,'
                    + base64.b64encode(buf.getvalue()).decode())
        except Exception:
            _logger.warning("QR code generation failed", exc_info=True)
            return False

    def _get_mono_qr_barcode_url(self):
        self.ensure_one()
        return self._make_qr_data_uri(self.mono_payment_link)

    def _get_mono_acquiring_journal(self):
        """Банківський журнал з налаштованим токеном Monobank Acquiring."""
        self.ensure_one()
        # Токен обмежено групою (#766): шукаємо через sudo, повертаємо
        # журнал у звичайному середовищі користувача.
        journal = self.env['account.journal'].sudo().search([
            ('type', '=', 'bank'),
            ('mono_acquiring_token', '!=', False),
            ('company_id', '=', self.company_id.id),
        ], limit=1).sudo(False)
        if not journal:
            raise UserError(_(
                "Не знайдено банківський журнал з токеном Monobank Acquiring. "
                "Налаштуйте токен у Бухгалтерія → Налаштування → Журнали."))
        return journal

    # ------------------------------------------------------------------
    # Overridable per consumer
    # ------------------------------------------------------------------

    def _mono_amount(self):
        raise NotImplementedError

    def _mono_basket(self):
        return []

    def _mono_reference(self):
        self.ensure_one()
        return self.name or ''

    def _mono_destination(self):
        self.ensure_one()
        return _("Оплата %s") % (self.name or '')

    @staticmethod
    def _mono_basket_line(name, qty, subtotal, unit, code, icon):
        qty = qty or 1
        return {
            'name': name,
            'qty': qty,
            'sum': int(round(subtotal / qty * 100)),
            'unit': unit or 'шт.',
            'code': code,
            'icon': icon,
        }

    def _mono_product_icon(self, product):
        base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url')
        return (f"{base_url}/web/image?model=product.template"
                f"&field=image_128&id={product.product_tmpl_id.id}")

    # ------------------------------------------------------------------
    # Action
    # ------------------------------------------------------------------

    def action_create_mono_link(self):
        """Створити рахунок Monobank Acquiring і зберегти посилання на оплату."""
        self.ensure_one()
        amount = self._mono_amount()
        if not amount or amount <= 0:
            raise UserError(_("Немає суми до оплати."))

        currency = self.currency_id
        if not currency.iso_numeric:
            raise UserError(_(
                "Для валюти %s не задано цифровий код ISO 4217.") % currency.name)
        minor = self._mono_to_minor(amount, currency)

        journal = self._get_mono_acquiring_journal()
        base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url')

        payload = {
            # Сума і валюта — документа: раніше завжди йшло 980 (UAH).
            'amount': minor,
            'ccy': currency.iso_numeric,
            'webHookUrl': f"{base_url}{MONO_WEBHOOK_PATH}",
            'merchantPaymInfo': {
                'reference': self._mono_reference(),
                'destination': self._mono_destination(),
                'basketOrder': self._mono_basket(),
            },
            'paymentType': 'debit',
        }

        resp = requests.post(
            MONO_INVOICE_URL,
            json=payload,
            headers={
                # sudo-ok: токен читає лише сервер для запиту в API (#766).
                'X-Token': journal.sudo().mono_acquiring_token,
                'X-Cms': 'odoo',
                'X-Cms-Version': '19.0',
            },
            timeout=15,
        )
        if resp.status_code != 200:
            raise UserError(
                _("Monobank API помилка %s: %s") % (resp.status_code, resp.text))

        result = resp.json()
        self.write({
            'mono_payment_link': result.get('pageUrl'),
            'mono_invoice_id': result.get('invoiceId'),
            'mono_amount': minor,
            'mono_ccy': currency.iso_numeric,
            'mono_paid': False,
        })

    # ------------------------------------------------------------------
    # Webhook
    # ------------------------------------------------------------------

    def _mono_check_paid_data(self, data):
        """Звірити підписані дані webhook із запитаним посиланням.

        Повертає суму оплати у валюті документа або None, якщо дані не
        збігаються з тим, що було запитано (сума, валюта, invoiceId).
        """
        self.ensure_one()
        amount = data.get('amount')
        final = data.get('finalAmount', amount)
        ccy = data.get('ccy')
        if (not self.mono_amount or not self.mono_ccy
                or data.get('invoiceId') != self.mono_invoice_id
                or type(amount) is not int or type(final) is not int
                or type(ccy) is not int
                or amount != self.mono_amount or final != self.mono_amount
                or ccy != self.mono_ccy
                or self.currency_id.iso_numeric != self.mono_ccy):
            return None
        return final / 10 ** self.currency_id.decimal_places
