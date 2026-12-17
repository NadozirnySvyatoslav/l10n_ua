"""Провайдер Укрексімбанку: сервісне API для ERP (EXIM API).

Специфікація: «Функціональна специфікація сервісного API Банку», v1.1
(АТ «Укрексімбанк», 28.03.2025):
https://eximb.com/assets/files/download/exim-documentation-api-v1_1.pdf

* HTTPS, POST, JSON, UTF-8; TLS 1.0/1.1 не підтримуються.
* ``{Url}/auth/login`` (user, password) → access/refresh-токени;
  ``{Url}/auth/refresh`` (refresh_token) → нова пара. Час дії — Unix time.
* ``{Url}/partner/process`` з ``Authorization: Bearer`` — усі запити даних:
  ``apiMethod`` / ``apiReqType`` / ``reqExtID`` / ``reqParams``.
* Адресу API ({Url}), логін і пароль банк видає після заяви на підключення;
  доступ обмежено IP-адресами, вказаними в заяві.

Платіжні інструкції (пакет API v2) у специфікації v1.1 не описані — їх тут
немає, доки не буде опису від банку.
"""
import json
import logging
import uuid
from datetime import datetime, timedelta

import requests

from odoo import _, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

EXIM_TIMEOUT = 60
# Дати в запитах і відповідях — «DD.MM.YYYY».
EXIM_DATE_FORMAT = '%d.%m.%Y'
# Максимум рядків у порції виписки за специфікацією («до 100»).
EXIM_PAGE_SIZE = 100
# Захист від нескінченного циклу, якщо банк поверне неправильний nextPageId.
EXIM_MAX_PAGES = 1000
# Запас до завершення дії токена.
EXIM_TOKEN_MARGIN = timedelta(minutes=1)
# operationTypeId: 0 — дебет (списання з рахунку), 1 — кредит (зарахування).
EXIM_DEBIT = 0


class L10nUaBankSyncConfig(models.Model):
    _inherit = 'l10n_ua.bank.sync.config'

    provider = fields.Selection(
        selection_add=[('exim', 'Ukreximbank (EXIM API)')],
        ondelete={'exim': 'set default'},
    )

    exim_api_url = fields.Char(
        string='API Address',
        help='Address of the Ukreximbank service API ({Url} in the '
             'specification). The bank sends it together with the login '
             'after signing the connection application.',
    )
    exim_login = fields.Char(
        string='API Login',
        groups='l10n_ua_account_base.group_ua_manager',
    )
    exim_password = fields.Char(
        string='API Password',
        groups='l10n_ua_account_base.group_ua_manager',
    )
    exim_access_token = fields.Char(
        groups='base.group_system', copy=False)
    exim_access_expires = fields.Datetime(
        groups='base.group_system', copy=False)
    exim_refresh_token = fields.Char(
        groups='base.group_system', copy=False)
    exim_refresh_expires = fields.Datetime(
        groups='base.group_system', copy=False)

    # ------------------------------------------------------------------
    # Транспорт
    # ------------------------------------------------------------------
    @staticmethod
    def _exim_norm_iban(value):
        return (value or '').replace(' ', '').upper()

    def _exim_iban(self):
        self.ensure_one()
        return self._exim_norm_iban(self.bank_account_id.acc_number)

    def _exim_url(self, path):
        self.ensure_one()
        base = (self.exim_api_url or '').strip().rstrip('/')
        if not base:
            raise UserError(_('Please fill in the Ukreximbank API address '
                              '(the bank provides it with the login).'))
        if not base.lower().startswith('https://'):
            raise UserError(_('The Ukreximbank API address must start with https://'))
        return base + path

    def _exim_post(self, path, payload, token=None):
        """POST JSON → (HTTP-код, словник відповіді)."""
        headers = {'Content-Type': 'application/json; charset=utf-8'}
        if token:
            headers['Authorization'] = 'Bearer %s' % token
        try:
            response = requests.post(
                self._exim_url(path),
                data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                headers=headers, timeout=EXIM_TIMEOUT)
        except requests.exceptions.RequestException as e:
            raise UserError(_('Ukreximbank API connection failed: %s') % e)
        try:
            data = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise UserError(_(
                'Ukreximbank API returned an unexpected response (HTTP %(code)s): '
                '%(text)s', code=response.status_code,
                text=(response.text or '')[:300]))
        return response.status_code, data

    @staticmethod
    def _exim_unix(value):
        """Unix time (у прикладах специфікації — мілісекунди) → naive UTC."""
        try:
            value = float(value)
        except (TypeError, ValueError):
            return False
        if value > 1e11:
            value /= 1000.0
        return datetime.utcfromtimestamp(value)

    # ------------------------------------------------------------------
    # Авторизація
    # ------------------------------------------------------------------
    def _exim_store_tokens(self, data):
        token = data.get('access_token')
        if data.get('response_type') != 'ok' or not token:
            raise UserError(_(
                'Ukreximbank API authorization failed: %s')
                % (data.get('error_description') or _('unknown error')))
        self.sudo().write({
            'exim_access_token': token,
            'exim_access_expires': self._exim_unix(data.get('access_expires_in')),
            'exim_refresh_token': data.get('refresh_token') or False,
            'exim_refresh_expires': self._exim_unix(data.get('refresh_expires_in')),
        })
        return token

    def _exim_login(self):
        config = self.sudo()
        if not config.exim_login or not config.exim_password:
            raise UserError(_('Please fill in the Ukreximbank API login and password'))
        _logger.info('Ukreximbank: login (config %s)', self.id)
        _code, data = self._exim_post('/auth/login', {
            'user': config.exim_login, 'password': config.exim_password})
        return self._exim_store_tokens(data)

    def _exim_token(self, force=False):
        """Чинний access-токен: з кешу, через refresh-токен або новий вхід."""
        self.ensure_one()
        config = self.sudo()
        soon = fields.Datetime.now() + EXIM_TOKEN_MARGIN
        if (not force and config.exim_access_token and config.exim_access_expires
                and config.exim_access_expires > soon):
            return config.exim_access_token
        if (config.exim_refresh_token and config.exim_refresh_expires
                and config.exim_refresh_expires > soon):
            _code, data = self._exim_post(
                '/auth/refresh', {'refresh_token': config.exim_refresh_token})
            if data.get('response_type') == 'ok':
                return self._exim_store_tokens(data)
            _logger.info('Ukreximbank: refresh rejected (%s), logging in again',
                         data.get('error_description'))
        return self._exim_login()

    # ------------------------------------------------------------------
    # Запити даних
    # ------------------------------------------------------------------
    @staticmethod
    def _exim_failed(data):
        """Відповідь з помилкою: є fullErrText або fullResult false/0."""
        result = data.get('fullResult')
        return bool(data.get('fullErrText')) or result is False \
            or str(result).strip().lower() in ('false', '0')

    def _exim_process(self, method, req_type, params=None):
        """``/partner/process`` → respData; прострочений токен оновлюється раз."""
        self.ensure_one()
        payload = {
            'apiMethod': method,
            'apiReqType': req_type,
            'reqExtID': str(uuid.uuid4()),
            'reqParams': params,
        }
        _logger.info('Ukreximbank: %s/%s', method, req_type)
        code, data = self._exim_post('/partner/process', payload, self._exim_token())
        if code == 401:
            code, data = self._exim_post(
                '/partner/process', payload, self._exim_token(force=True))
        if self._exim_failed(data):
            raise UserError(_(
                'Ukreximbank API error in %(method)s/%(type)s: %(text)s',
                method=method, type=req_type,
                text=' '.join(filter(None, [data.get('fullMsgText'),
                                            data.get('fullErrText')]))
                or _('HTTP %s') % code))
        resp = data.get('respData')
        # За специфікацією respData — «підготовлена JSON-відповідь» (string),
        # у прикладах — об'єкт: приймаємо обидва варіанти.
        if isinstance(resp, str):
            try:
                resp = json.loads(resp) if resp.strip() else None
            except ValueError:
                raise UserError(_('Ukreximbank API returned unreadable respData'))
        return resp

    def _exim_currency_code(self):
        currency = self.journal_id.currency_id or self.company_id.currency_id
        return int(currency.iso_numeric or 980)

    def _exim_list_accounts(self):
        rows = self._exim_process('ACCOUNT', 'InfoCommon', {'accountStan': 1}) or []
        return [r for r in rows if isinstance(r, dict)]

    # ------------------------------------------------------------------
    # Виписка
    # ------------------------------------------------------------------
    def _fetch_from_bank(self, date_from, date_to):
        """DOCUMENT/AccountStatement за період, усі порції."""
        self.ensure_one()
        if self.provider != 'exim':
            return super()._fetch_from_bank(date_from, date_to)

        iban = self._exim_iban()
        if not iban:
            raise UserError(_('Set the IBAN on the bank journal'))
        currency = self._exim_currency_code()
        # У таблиці специфікації ключ «IBAN», у прикладі запиту — «iban»;
        # необов'язкові/невідомі параметри банк ігнорує, тож передаємо обидва.
        accounts = [{'IBAN': iban, 'iban': iban, 'currencyId': [currency]}]
        documents = []
        page = 0
        for _i in range(EXIM_MAX_PAGES):
            resp = self._exim_process('DOCUMENT', 'AccountStatement', {
                'accounts': accounts,
                'dateFrom': date_from.strftime(EXIM_DATE_FORMAT),
                'dateTill': date_to.strftime(EXIM_DATE_FORMAT),
                'pageId': page,
                'limitRowCount': EXIM_PAGE_SIZE,
                'isShortInfo': 1,
            }) or {}
            docs = resp.get('documents') or []
            documents.extend(d for d in docs if isinstance(d, dict))
            next_page = resp.get('nextPageId')
            total = resp.get('allPageCount')
            try:
                next_page = int(next_page)
            except (TypeError, ValueError):
                break
            if not docs or next_page <= page or (
                    total is not None and next_page >= int(total)):
                break
            page = next_page
        else:
            raise UserError(_('Ukreximbank statement has too many pages'))
        return {
            'api_type': 'exim_statement',
            'iban': iban,
            'currency_id': currency,
            'date_from': date_from.isoformat(),
            'date_to': date_to.isoformat(),
            'documents': documents,
        }

    @staticmethod
    def _exim_date(value):
        try:
            return datetime.strptime((value or '').strip()[:10], EXIM_DATE_FORMAT).date()
        except ValueError:
            return None

    def _parse_transactions(self, raw_data):
        """Документи виписки → транзакції (кредит +, дебет −; сума в копійках)."""
        self.ensure_one()
        if self.provider != 'exim':
            return super()._parse_transactions(raw_data)

        own_iban = self._exim_norm_iban((raw_data or {}).get('iban')) or self._exim_iban()
        currency = (raw_data or {}).get('currency_id')
        transactions = []
        for doc in (raw_data or {}).get('documents') or []:
            if currency and doc.get('currencyId') not in (None, '') \
                    and int(doc['currencyId']) != int(currency):
                continue
            try:
                amount = int(doc.get('amount')) / 100.0
            except (TypeError, ValueError):
                raise UserError(_(
                    'Cannot read the amount "%(amount)s" of Ukreximbank document '
                    '%(no)s.', amount=doc.get('amount'), no=doc.get('documentNo') or '-'))
            if not amount:
                continue
            ib_db = self._exim_norm_iban(doc.get('ibanDb'))
            ib_cr = self._exim_norm_iban(doc.get('ibanCr'))
            op = doc.get('operationTypeId')
            if op in (0, 1, '0', '1'):
                outgoing = int(op) == EXIM_DEBIT
            elif own_iban and own_iban in (ib_db, ib_cr) and ib_db != ib_cr:
                outgoing = ib_db == own_iban
            else:
                raise UserError(_(
                    'Cannot determine the direction of Ukreximbank document %s.')
                    % (doc.get('documentNo') or doc.get('id') or '-'))
            date = self._exim_date(doc.get('balanceDate')) \
                or self._exim_date(doc.get('documentDate'))
            if not date:
                raise UserError(_(
                    'Cannot read the date of Ukreximbank document %s.')
                    % (doc.get('documentNo') or doc.get('id') or '-'))
            if doc.get('id') in (None, ''):
                raise UserError(_(
                    'Ukreximbank document %s has no id.') % (doc.get('documentNo') or '-'))
            side = 'Cr' if outgoing else 'Db'
            transactions.append({
                'id': 'EXIM-%s' % doc['id'],
                'date': date.isoformat(),
                'amount': -abs(amount) if outgoing else abs(amount),
                'description': doc.get('platpurpose') or '',
                'partner_name': doc.get('name' + side) or '',
                'partner_iban': ib_cr if outgoing else ib_db,
                'partner_edrpou': (doc.get('identifycode' + side) or '').strip(),
            })
        return transactions

    # ------------------------------------------------------------------
    # Дії користувача
    # ------------------------------------------------------------------
    @staticmethod
    def _exim_notify(title, message, kind, sticky=False):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'title': title, 'message': message,
                       'type': kind, 'sticky': sticky},
        }

    def action_test_connection(self):
        self.ensure_one()
        if self.provider != 'exim':
            return super().action_test_connection()
        deal = self._exim_process('INFO', 'APIDealInfo') or {}
        if isinstance(deal, list):
            deal = deal[0] if deal and isinstance(deal[0], dict) else {}
        return self._exim_notify(
            _('Success'),
            _('Connected to Ukreximbank: %(client)s (%(code)s), package '
              '«%(pack)s», status %(status)s, valid %(start)s – %(finish)s',
              client=deal.get('clientName') or '-', code=deal.get('clientCode') or '-',
              pack=deal.get('apiPackName') or '-', status=deal.get('accessStatus') or '-',
              start=deal.get('accessDateStart') or '-',
              finish=deal.get('accessDateFinish') or '-'),
            'success')

    def action_exim_fetch_accounts(self):
        self.ensure_one()
        iban = self._exim_iban()
        lines = []
        for row in self._exim_list_accounts():
            account = self._exim_norm_iban(row.get('accountNo'))
            lines.append('%s | %s | %s%s' % (
                account, row.get('currencyId') or '-', row.get('dateOpen') or '-',
                ' ✓' if account == iban else ''))
        return self._exim_notify(
            _('Available Accounts'),
            '\n'.join(lines) or _('No accounts found'), 'info', sticky=True)
