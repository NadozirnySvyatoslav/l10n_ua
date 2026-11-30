import contextlib
import logging
import os
import tempfile
import uuid
from datetime import timedelta

import requests

from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.http import request

_logger = logging.getLogger(__name__)

AUTH_MODES = [
    ('oauth2', 'OAuth2 (client credentials)'),
    ('mtls_qwac_sca', 'mTLS QWAC + client consent (NBU standard)'),
]

CONSENT_STATUSES = [
    ('received', 'Received (awaiting confirmation)'),
    ('rejected', 'Rejected'),
    ('partiallyAuthorised', 'Partially Authorised'),
    ('valid', 'Valid'),
    ('expired', 'Expired'),
    ('revokedByPsu', 'Revoked by Client'),
    ('terminatedByTpp', 'Terminated'),
    ('replacedByTpp', 'Replaced'),
]
SCA_STATUSES = [
    ('started', 'Started'),
    ('received', 'Received'),
    ('psuIdentified', 'Client Identified'),
    ('finalised', 'Finalised'),
    ('failed', 'Failed'),
]
# Права згоди за стандартом НБУ (NextGenPSD2, detailed consent).
CONSENT_RIGHTS = ['balances', 'transactions', 'accountDetails']
# Коди помилок, після яких потрібна нова згода.
CONSENT_ERRORS = ('CONSENT_UNKNOWN', 'CONSENT_INVALID', 'CONSENT_EXPIRED')

MANAGER_GROUP = 'l10n_ua_account_base.group_ua_manager'


class L10nUaBankProfile(models.Model):
    """Параметри каналу API у профілі банку (ADR 0017).

    Адреси, ліміти й режим автентифікації — властивості банку, спільні для
    всіх рахунків. Секретів і згоди тут немає: вони лише в конфігу рахунку.
    """
    _inherit = 'l10n_ua.bank.profile'

    ob_auth_mode = fields.Selection(
        AUTH_MODES, string='Authentication', default='mtls_qwac_sca')
    ob_url_sandbox = fields.Char(string='Sandbox URL')
    ob_url_production = fields.Char(string='Production URL')
    ob_max_days = fields.Integer(
        string='Max Days per Statement Request', default=31)
    ob_consent_max_days = fields.Integer(
        string='Max Consent Validity (days)', default=90)
    ob_max_frequency = fields.Integer(
        string='Max Requests per Day', default=4,
        help='frequencyPerDay: звернень до рахунку на добу без участі клієнта.')
    ob_page_limit = fields.Integer(string='Statement Page Size', default=100)
    ob_max_pages = fields.Integer(string='Max Statement Pages', default=50)
    ob_currencies = fields.Char(
        string='Consent Currencies', default='UAH,USD,EUR',
        help='Валюти рахунків, для яких банк дає згоду, через кому.')
    ob_sandbox_header = fields.Boolean(
        string='Sandbox Consent State Header', default=False,
        help='Пісочниця банку приймає Target-Consent-State замість '
             'підтвердження в застосунку.')
    ob_app_name = fields.Char(
        string='Bank App Name',
        help='Назва застосунку банку, де клієнт підтверджує згоду.')


class L10nUaBankSyncConfig(models.Model):
    """Провайдер Open Banking (PSD2 / Berlin Group NextGenPSD2) — #198, #755.

    Два режими автентифікації (ADR 0017):
    - OAuth2 client_credentials — конфіг без профілю банку, `ob_base_url`
      і креденшли задаються вручну (поведінка до #755);
    - mTLS із сертифікатом QWAC + згода клієнта з підтвердженням у застосунку
      банку (SCA DECOUPLED) — стандарт Open Banking НБУ. Адреси й ліміти
      беруться з профілю банку під час роботи, сертифікат, ключ і згода —
      з конфігу рахунку.
    """
    _inherit = 'l10n_ua.bank.sync.config'

    provider = fields.Selection(
        selection_add=[('openbanking', 'Open Banking (PSD2)')],
        ondelete={'openbanking': 'set default'},
    )

    ob_auth_mode = fields.Selection(
        AUTH_MODES, string='Authentication',
        compute='_compute_ob_auth_mode')

    # --- OAuth2 (без профілю) -------------------------------------------
    ob_base_url = fields.Char(
        string='Open Banking Base URL',
        help='Базовий URL API банку/агрегатора (Berlin Group NextGenPSD2).')
    ob_token_url = fields.Char(
        string='OAuth2 Token URL',
        help='Ендпоінт видачі токена (client_credentials).')
    ob_client_id = fields.Char(string='Client ID')
    ob_client_secret = fields.Char(
        string='Client Secret', groups=MANAGER_GROUP)

    # --- mTLS QWAC + згода (профіль банку) --------------------------------
    ob_environment = fields.Selection(
        [('sandbox', 'Sandbox'), ('production', 'Production')],
        string='Environment', default='sandbox')
    ob_cert_file = fields.Binary(
        string='Client Certificate', attachment=True, groups=MANAGER_GROUP,
        help='QWAC certificate for mTLS: PEM/DER, or a PKCS#12 bundle '
             '(.p12/.pfx) that already contains the private key.')
    ob_cert_filename = fields.Char(string='Certificate File Name')
    ob_key_file = fields.Binary(
        string='Private Key', attachment=True, groups=MANAGER_GROUP,
        help='Private key of the certificate (PEM/DER). Not needed for '
             'PKCS#12 or when the PEM certificate file includes the key.')
    ob_key_filename = fields.Char(string='Private Key File Name')
    ob_key_password = fields.Char(
        string='Key Password', groups=MANAGER_GROUP,
        help='Password of an encrypted private key or of a PKCS#12 bundle.')
    ob_psu_id_type = fields.Selection(
        [('IBAN', 'IBAN'), ('LOGIN', 'Login')],
        string='PSU ID Type', default='IBAN')
    ob_psu_id = fields.Char(
        string='PSU ID',
        help='Client identifier in the bank: account IBAN or online '
             'banking login.')
    ob_corporate_id = fields.Char(
        string='Corporate IBAN',
        help='Required for legal entities: IBAN of the corporate client '
             '(PSU-Corporate-ID).')
    ob_account_iban = fields.Char(
        string='Open Banking Account IBAN',
        help='IBAN of the account to import. Defaults to the bank account '
             'of the journal.')
    ob_consent_days = fields.Integer(
        string='Consent Validity (days)',
        help='Empty — the maximum allowed by the bank profile.')
    ob_frequency_per_day = fields.Integer(
        string='Requests per Day',
        help='Empty — the maximum allowed by the bank profile. Every '
             'statement page and every accounts request counts.')
    ob_sandbox_consent_state = fields.Selection(
        [('valid', 'Confirmed'), ('rejected', 'Rejected')],
        string='Sandbox Result', default='valid')

    # --- стан згоди (спільний для обох режимів) ---------------------------
    ob_account_resource_id = fields.Char(
        string='Account Resource ID', copy=False,
        help='Ідентифікатор рахунку в API (account-id).')
    ob_consent_id = fields.Char(string='Consent ID', copy=False)
    ob_consent_valid_until = fields.Date(
        string='Consent Valid Until', copy=False)
    ob_consent_status = fields.Selection(
        CONSENT_STATUSES, string='Consent Status', readonly=True, copy=False)
    ob_authorisation_id = fields.Char(
        string='Authorisation ID', readonly=True, copy=False)
    ob_sca_status = fields.Selection(
        SCA_STATUSES, string='Confirmation Status', readonly=True, copy=False)
    ob_psu_message = fields.Char(
        string='Bank Message', readonly=True, copy=False)

    @api.depends('bank_profile_id.ob_auth_mode', 'channel')
    def _compute_ob_auth_mode(self):
        for rec in self:
            rec.ob_auth_mode = rec._ob_mode()

    def _l10n_ua_channel_provider(self, channel):
        if channel == 'api':
            return 'openbanking'
        return super()._l10n_ua_channel_provider(channel)

    def _ob_mode(self):
        """Режим автентифікації: з профілю банку (канал API) або OAuth2."""
        self.ensure_one()
        if self.bank_profile_id and self.channel == 'api':
            return self.bank_profile_id.ob_auth_mode or 'oauth2'
        return 'oauth2'

    def _ob_is_mtls(self):
        return self.provider == 'openbanking' and self._ob_mode() == 'mtls_qwac_sca'

    # ------------------------------------------------------------------
    # Спільне
    # ------------------------------------------------------------------
    @staticmethod
    def _ob_norm_iban(value):
        """IBAN рядком або з обʼєкта рахунку {'iban'|'bban'}."""
        if isinstance(value, dict):
            value = value.get('iban') or value.get('bban')
        return (value or '').replace(' ', '').upper()

    @staticmethod
    def _ob_amount(value):
        """Сума: обʼєкт {'amount'}, число або рядок ('5768,2', '1 056')."""
        if isinstance(value, dict):
            value = value.get('amount')
        if isinstance(value, (int, float)):
            return float(value)
        text = (str(value or '0').replace(' ', '').replace('\xa0', '')
                .replace(',', '.'))
        try:
            return float(text)
        except ValueError:
            return 0.0

    @staticmethod
    def _ob_notify(title, message, kind, sticky=False):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': title, 'message': message,
                'type': kind, 'sticky': sticky,
            },
        }

    def _ob_bank_name(self):
        self.ensure_one()
        return self.bank_profile_id.name or _('the bank')

    # ------------------------------------------------------------------
    # OAuth2
    # ------------------------------------------------------------------
    def _ob_get_token(self):
        """Отримати access-токен (client_credentials)."""
        self.ensure_one()
        if not (self.ob_token_url and self.ob_client_id):
            raise UserError(_('Заповніть OAuth2 Token URL та Client ID.'))
        resp = requests.post(self.ob_token_url, data={
            'grant_type': 'client_credentials',
            'client_id': self.ob_client_id,
            'client_secret': self.sudo().ob_client_secret or '',
        }, timeout=30)
        resp.raise_for_status()
        token = resp.json().get('access_token')
        if not token:
            raise UserError(_('API не повернув access_token.'))
        return token

    def _ob_headers(self, token):
        headers = {'Authorization': 'Bearer %s' % token, 'Accept': 'application/json'}
        if self.ob_consent_id:
            headers['Consent-ID'] = self.ob_consent_id
        return headers

    def action_check_consent(self):
        """Перевірити чинність згоди за строком дії."""
        self.ensure_one()
        if self._ob_is_mtls():
            self._ob_check_consent()
            return True
        if not self.ob_consent_id:
            raise UserError(_('Немає Consent ID — спершу отримайте згоду.'))
        today = fields.Date.context_today(self)
        if self.ob_consent_valid_until and self.ob_consent_valid_until < today:
            raise UserError(_(
                'Згода недійсна (дійсна до %s). Поновіть згоду.'
            ) % self.ob_consent_valid_until)
        return True

    # ------------------------------------------------------------------
    # mTLS QWAC: параметри запиту
    # ------------------------------------------------------------------
    def _ob_profile(self):
        self.ensure_one()
        if not self.bank_profile_id:
            raise UserError(_('Choose the bank profile of the account.'))
        return self.bank_profile_id

    def _ob_iban(self):
        self.ensure_one()
        return self._ob_norm_iban(
            self.ob_account_iban or self.bank_account_id.account_number)

    def _ob_currency(self):
        self.ensure_one()
        return (self.journal_id.currency_id or self.company_id.currency_id).name

    def _ob_api_url(self):
        self.ensure_one()
        profile = self._ob_profile()
        url = (profile.ob_url_production if self.ob_environment == 'production'
               else profile.ob_url_sandbox)
        if not url:
            raise UserError(_(
                'Bank profile "%(bank)s" has no API URL for %(env)s.') % {
                    'bank': profile.name, 'env': self.ob_environment or 'sandbox'})
        return url.rstrip('/')

    def _ob_limit(self, value, maximum):
        """Значення конфігу в межах ліміту профілю (порожнє — максимум)."""
        maximum = max(maximum or 1, 1)
        return min(max(value or maximum, 1), maximum)

    @staticmethod
    def _ob_psu_ip():
        """IP користувача для PSU-IP-Address (у cron запиту немає)."""
        if request:
            return request.httprequest.remote_addr or '127.0.0.1'
        return '127.0.0.1'

    def _ob_psu_headers(self):
        """Заголовки ідентифікації користувача — для створення згоди."""
        self.ensure_one()
        if not self.ob_psu_id:
            raise UserError(_(
                'Fill in PSU ID (account IBAN or online banking login).'))
        headers = {
            'PSU-ID': self.ob_psu_id.strip(),
            'PSU-ID-Type': self.ob_psu_id_type or 'IBAN',
            'PSU-IP-Address': self._ob_psu_ip(),
        }
        if self.ob_corporate_id:
            headers['PSU-Corporate-ID'] = self._ob_norm_iban(self.ob_corporate_id)
            headers['PSU-Corporate-ID-Type'] = 'IBAN'
        return headers

    # ------------------------------------------------------------------
    # mTLS: сертифікат і ключ
    # ------------------------------------------------------------------
    def _ob_pem_material(self):
        """(cert_pem, key_pem) з завантажених файлів; ключ — без пароля.

        requests приймає лише незашифрований PEM, тому PKCS#12, DER і
        зашифровані ключі розпаковуємо через cryptography.
        """
        self.ensure_one()
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.serialization import pkcs12

        record = self.sudo()
        if not record.ob_cert_file:
            raise UserError(_('Upload the client certificate (QWAC).'))
        cert_data = record.ob_cert_file.content
        key_data = record.ob_key_file.content if record.ob_key_file else b''
        password = (record.ob_key_password or '').encode() or None

        def key_to_pem(key):
            return key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption())

        try:
            if b'-----BEGIN' not in cert_data:
                try:
                    cert = x509.load_der_x509_certificate(cert_data)
                except ValueError:
                    key, cert, extra = pkcs12.load_key_and_certificates(
                        cert_data, password)
                    if not (key and cert):
                        raise UserError(_(
                            'The PKCS#12 file has no certificate or private key.'))
                    chain = b''.join(
                        c.public_bytes(serialization.Encoding.PEM)
                        for c in [cert] + list(extra or []))
                    return chain, key_to_pem(key)
                cert_data = cert.public_bytes(serialization.Encoding.PEM)
            if not key_data and b'PRIVATE KEY-----' in cert_data:
                key_data = cert_data
            if not key_data:
                raise UserError(_('Upload the private key of the certificate.'))
            if b'-----BEGIN' in key_data:
                key = serialization.load_pem_private_key(key_data, password)
            else:
                key = serialization.load_der_private_key(key_data, password)
        except (ValueError, TypeError) as e:
            raise UserError(_(
                'Cannot read the certificate or private key: %s') % e) from e
        return cert_data, key_to_pem(key)

    @contextlib.contextmanager
    def _ob_client_cert(self):
        """Тимчасові файли (cert, key) для requests; видаляються після запиту."""
        cert_pem, key_pem = self._ob_pem_material()
        with tempfile.TemporaryDirectory(prefix='ob_') as tmp:
            paths = []
            for name, data in (('cert.pem', cert_pem), ('key.pem', key_pem)):
                path = os.path.join(tmp, name)
                fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
                with os.fdopen(fd, 'wb') as fh:
                    fh.write(data)
                paths.append(path)
            yield tuple(paths)

    # ------------------------------------------------------------------
    # mTLS: HTTP
    # ------------------------------------------------------------------
    @staticmethod
    def _ob_error_text(response):
        """Текст помилки з ResponseClientMessages (apiClientMessages[])."""
        try:
            data = response.json()
        except ValueError:
            return response.text[:500], []
        messages = (data or {}).get('apiClientMessages') or []
        codes = [m.get('code') for m in messages if m.get('code')]
        text = '; '.join(
            '%s: %s' % (m.get('code', ''), m.get('text', '')) for m in messages)
        return text or response.text[:500], codes

    def _ob_request(self, method, path, headers=None, params=None, payload=None):
        """Запит до API банку з mTLS і новим X-Request-ID."""
        self.ensure_one()
        url = self._ob_api_url() + path
        bank = self._ob_bank_name()
        all_headers = {
            'X-Request-ID': str(uuid.uuid4()),
            'Accept': 'application/json',
            'Content-Type': 'application/json',
        }
        all_headers.update(headers or {})
        _logger.info('Open Banking %s: %s %s %s', bank, method, path, params or '')
        with self._ob_client_cert() as cert:
            try:
                response = requests.request(
                    method, url, headers=all_headers, params=params,
                    json=payload, cert=cert, timeout=60)
            except requests.exceptions.RequestException as e:
                raise UserError(_('Connection to %(bank)s failed: %(err)s') % {
                    'bank': bank, 'err': e}) from e
        _logger.info('Open Banking %s: response %s (X-Request-ID %s)',
                     bank, response.status_code, all_headers['X-Request-ID'])

        if response.status_code == 429:
            raise UserError(_(
                '%(bank)s request limit exceeded (up to %(n)d requests per day '
                'per consent). Try again tomorrow.') % {
                    'bank': bank, 'n': self._ob_profile().ob_max_frequency})
        if response.status_code >= 400:
            text, codes = self._ob_error_text(response)
            if set(codes) & set(CONSENT_ERRORS):
                raise UserError(_(
                    '%(bank)s consent is not valid (%(text)s). Create a new '
                    'consent and confirm it in the bank app.') % {
                        'bank': bank, 'text': text})
            raise UserError(_('%(bank)s API error %(status)s: %(text)s') % {
                'bank': bank, 'status': response.status_code, 'text': text})
        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    def _ob_consent_headers(self):
        self.ensure_one()
        return {'Consent-ID': self.ob_consent_id}

    # ------------------------------------------------------------------
    # mTLS: згода (consent) на доступ до рахунку
    # ------------------------------------------------------------------
    def _ob_consent_payload(self):
        self.ensure_one()
        profile = self._ob_profile()
        iban = self._ob_iban()
        if not iban:
            raise UserError(_(
                'Fill in Account IBAN or set a bank account on the journal.'))
        currency = self._ob_currency()
        allowed = [c.strip().upper() for c in (profile.ob_currencies or '').split(',')
                   if c.strip()]
        if allowed and currency not in allowed:
            raise UserError(_(
                '%(bank)s Open Banking does not support account currency '
                '%(cur)s.') % {'bank': profile.name, 'cur': currency})
        days = self._ob_limit(self.ob_consent_days, profile.ob_consent_max_days)
        frequency = self._ob_limit(
            self.ob_frequency_per_day, profile.ob_max_frequency)
        valid_to = fields.Date.context_today(self) + timedelta(days=days)
        return {
            'access': {
                'payments': [{
                    'account': {'iban': iban, 'currency': currency},
                    'rights': CONSENT_RIGHTS,
                }],
            },
            'consentType': 'detailed',
            'recurringIndicator': 'true',
            'validTo': valid_to.isoformat(),
            'frequencyPerDay': frequency,
        }

    def action_ob_create_consent(self):
        """Створити згоду і стартувати її підтвердження в застосунку банку."""
        self.ensure_one()
        profile = self._ob_profile()
        payload = self._ob_consent_payload()
        consent = self._ob_request(
            'POST', '/consents/account-access',
            headers=self._ob_psu_headers(), payload=payload)
        consent_id = consent.get('consentId')
        if not consent_id:
            raise UserError(_('%s did not return a consent ID.') % profile.name)

        auth_headers = {'PSU-IP-Address': self._ob_psu_ip()}
        if (self.ob_environment != 'production' and profile.ob_sandbox_header
                and self.ob_sandbox_consent_state):
            auth_headers['Target-Consent-State'] = self.ob_sandbox_consent_state
        auth = self._ob_request(
            'POST', '/consents/account-access/%s/authorisations' % consent_id,
            headers=auth_headers)

        message = (auth.get('psuMessage') or consent.get('psuMessage')
                   or _('Confirm the consent in %(app)s, then press '
                        '"Refresh Consent".') % {
                            'app': profile.ob_app_name or _('the bank app')})
        self.write({
            'ob_consent_id': consent_id,
            'ob_consent_status': consent.get('consentStatus') or 'received',
            'ob_consent_valid_until': payload['validTo'],
            'ob_authorisation_id': auth.get('authorisationId') or False,
            'ob_sca_status': auth.get('scaStatus') or False,
            'ob_psu_message': message,
            'ob_account_resource_id': False,
        })
        return self._ob_notify(_('Consent created'), message, 'info', sticky=True)

    def action_ob_refresh_consent(self):
        """Оновити статус згоди; після підтвердження — отримати ID рахунку."""
        self.ensure_one()
        self._ob_refresh_consent()
        if self.ob_consent_status == 'valid' and not self.ob_account_resource_id:
            self._ob_fetch_account_resource_id()
        status = dict(CONSENT_STATUSES).get(
            self.ob_consent_status, self.ob_consent_status or '')
        return self._ob_notify(
            _('%s consent') % self._ob_bank_name(),
            _('Consent status: %(status)s, valid to %(date)s.') % {
                'status': status, 'date': self.ob_consent_valid_until or '-'},
            'success' if self.ob_consent_status == 'valid' else 'warning')

    def _ob_refresh_consent(self):
        self.ensure_one()
        if not self.ob_consent_id:
            raise UserError(_('No consent yet: press "Create Consent".'))
        consent = self._ob_request(
            'GET', '/consents/account-access/%s' % self.ob_consent_id)
        vals = {'ob_consent_status': consent.get('consentStatus') or False}
        if consent.get('validTo'):
            vals['ob_consent_valid_until'] = consent['validTo'][:10]
        if self.ob_authorisation_id:
            sca = self._ob_request(
                'GET', '/consents/%s/authorisations/%s' % (
                    self.ob_consent_id, self.ob_authorisation_id))
            vals['ob_sca_status'] = sca.get('scaStatus') or False
        self.write(vals)

    def _ob_fetch_account_resource_id(self):
        """Знайти resourceId рахунку за IBAN серед рахунків згоди."""
        self.ensure_one()
        data = self._ob_request(
            'GET', '/accounts', headers=self._ob_consent_headers())
        iban = self._ob_iban()
        accounts = data.get('accounts') or []
        account = next(
            (a for a in accounts
             if self._ob_norm_iban(a.get('iban')) == iban), None)
        if not account:
            raise UserError(_(
                'Account %(iban)s is not among the consent accounts: %(list)s')
                % {'iban': iban,
                   'list': ', '.join(a.get('iban', '') for a in accounts) or '-'})
        self.ob_account_resource_id = account.get('resourceId')
        return self.ob_account_resource_id

    def action_ob_revoke_consent(self):
        """Відкликати згоду в банку та очистити її дані."""
        self.ensure_one()
        if self.ob_consent_id:
            self._ob_request(
                'DELETE', '/consents/account-access/%s' % self.ob_consent_id)
        self.write({
            'ob_consent_id': False,
            'ob_consent_status': 'terminatedByTpp',
            'ob_consent_valid_until': False,
            'ob_authorisation_id': False,
            'ob_sca_status': False,
            'ob_psu_message': False,
            'ob_account_resource_id': False,
        })
        return self._ob_notify(
            _('%s consent') % self._ob_bank_name(),
            _('Consent revoked.'), 'success')

    def _ob_check_consent(self):
        """Згода є, підтверджена і не прострочена."""
        self.ensure_one()
        if not self.ob_consent_id:
            raise UserError(_('No consent yet: press "Create Consent".'))
        if self.ob_consent_status != 'valid':
            raise UserError(_(
                'Consent is not confirmed (status: %s). Confirm it in the '
                'bank app and press "Refresh Consent".')
                % (self.ob_consent_status or '-'))
        today = fields.Date.context_today(self)
        if self.ob_consent_valid_until and self.ob_consent_valid_until < today:
            raise UserError(_(
                'Consent expired on %s. Create a new consent.')
                % self.ob_consent_valid_until)

    # ------------------------------------------------------------------
    # AISP: отримання виписки
    # ------------------------------------------------------------------
    def _fetch_from_bank(self, date_from, date_to):
        if self.provider != 'openbanking':
            return super()._fetch_from_bank(date_from, date_to)
        if self._ob_is_mtls():
            return self._ob_fetch_mtls(date_from, date_to)
        if not (self.ob_base_url and self.ob_account_resource_id):
            raise UserError(_(
                'Заповніть Base URL та Account Resource ID для Open Banking.'))
        self.action_check_consent()
        token = self._ob_get_token()
        url = '%s/v1/accounts/%s/transactions' % (
            self.ob_base_url.rstrip('/'), self.ob_account_resource_id)
        params = {'bookingStatus': 'booked'}
        if date_from:
            params['dateFrom'] = str(date_from)
        if date_to:
            params['dateTo'] = str(date_to)
        resp = requests.get(url, headers=self._ob_headers(token),
                            params=params, timeout=60)
        resp.raise_for_status()
        return resp.json()

    def _ob_fetch_mtls(self, date_from, date_to):
        """Проведені операції рахунку за період (mTLS, з пагінацією)."""
        self.ensure_one()
        profile = self._ob_profile()
        max_days = profile.ob_max_days or 31
        if (date_to - date_from).days > max_days:
            raise UserError(_(
                '%(bank)s API allows maximum %(n)d days per request.') % {
                    'bank': profile.name, 'n': max_days})
        if self.ob_consent_id and self.ob_consent_status in (
                'received', 'partiallyAuthorised'):
            # Клієнт міг уже підтвердити згоду в застосунку банку.
            self._ob_refresh_consent()
        self._ob_check_consent()
        resource_id = (self.ob_account_resource_id
                       or self._ob_fetch_account_resource_id())

        page_limit = profile.ob_page_limit or 100
        max_pages = profile.ob_max_pages or 50
        path = '/accounts/%s/transactions' % resource_id
        booked = []
        account = {}
        for page in range(max_pages):
            data = self._ob_request(
                'GET', path, headers=self._ob_consent_headers(), params={
                    'dateFrom': date_from.isoformat(),
                    'dateTo': date_to.isoformat(),
                    'bookingStatus': 'booked',
                    'limit': page_limit,
                    'offset': page * page_limit,
                })
            account = account or data.get('account') or {}
            items = (data.get('transactions') or {}).get('booked') or []
            booked.extend(items)
            if len(items) < page_limit:
                break
        else:
            _logger.warning('Open Banking %s: stopped after %d statement pages',
                            profile.name, max_pages)

        return {
            'api_type': 'transactions',
            'account_resource_id': resource_id,
            'iban': self._ob_norm_iban(account.get('iban')) or self._ob_iban(),
            'date_from': date_from.isoformat(),
            'date_to': date_to.isoformat(),
            'booked': booked,
        }

    def _parse_transactions(self, raw_data):
        """Операції NextGenPSD2 → словники транзакцій (Кт +, Дт −).

        Один розбір для обох режимів: OAuth2 повертає сиру відповідь банку
        ({'transactions': {'booked': [...]}}), mTLS — зібрані сторінки
        ({'booked': [...], 'iban': ...}). Рахунок контрагента — рядок або
        обʼєкт {'iban'}, назва — creditorName або creditor.name.
        """
        if self.provider != 'openbanking':
            return super()._parse_transactions(raw_data)

        raw_data = raw_data or {}
        booked = raw_data.get('booked')
        if booked is None:
            booked = (raw_data.get('transactions') or {}).get('booked') or []
        own_iban = self._ob_norm_iban(raw_data.get('iban'))
        transactions = []
        for txn in booked:
            amount = self._ob_amount(txn.get('transactionAmount'))
            if not amount:
                continue
            debtor_iban = self._ob_norm_iban(txn.get('debtorAccount'))
            creditor_iban = self._ob_norm_iban(txn.get('creditorAccount'))
            debtor_name = (txn.get('debtorName')
                           or (txn.get('debtor') or {}).get('name') or '')
            creditor_name = (txn.get('creditorName')
                             or (txn.get('creditor') or {}).get('name') or '')
            # Сума може приходити без знака: напрям визначаємо за тим, чий
            # рахунок у ролі платника (debtorAccount).
            outgoing = amount < 0 or bool(
                own_iban and debtor_iban == own_iban
                and creditor_iban != own_iban)
            if outgoing:
                name = creditor_name or debtor_name
                partner_iban = creditor_iban or debtor_iban
            else:
                name = debtor_name or creditor_name
                partner_iban = debtor_iban or creditor_iban
            date = (txn.get('bookingDate') or txn.get('valueDate')
                    or (txn.get('cardTransaction') or {}).get(
                        'transactionDateTime') or '')
            structured = txn.get('remittanceInformationStructured')
            transactions.append({
                'id': str(txn.get('transactionId') or txn.get('endToEndId') or ''),
                'date': date[:10],
                'amount': -abs(amount) if outgoing else abs(amount),
                'description': (txn.get('remittanceInformationUnstructured')
                                or (structured if isinstance(structured, str)
                                    else '')
                                or txn.get('additionalTransactionInformation')
                                or txn.get('bankTransactionCodeProprietary')
                                or ''),
                'partner_name': name,
                'partner_iban': partner_iban,
                'partner_edrpou': '',
            })
        return transactions

    def action_test_connection(self):
        """mTLS: перевірити сертифікат і ключ, а за наявності згоди — її стан."""
        self.ensure_one()
        if not self._ob_is_mtls():
            return super().action_test_connection()
        if not self.ob_consent_id:
            # Без згоди перевіряємо лише сертифікат і ключ.
            self._ob_pem_material()
            return self._ob_notify(
                _('Success'),
                _('Certificate and key are valid. Now press "Create Consent".'),
                'success')
        return self.action_ob_refresh_consent()

    # ------------------------------------------------------------------
    # PISP: ініціювання платежу (Berlin Group PIS)
    # ------------------------------------------------------------------
    def _ob_payment_payload(self, payer_iban, creditor_name, creditor_iban,
                            amount, currency='UAH', purpose=''):
        """Стандартний payload SEPA/SCT для ініціювання платежу."""
        return {
            'debtorAccount': {'iban': payer_iban},
            'creditorName': creditor_name,
            'creditorAccount': {'iban': creditor_iban},
            'instructedAmount': {'currency': currency, 'amount': '%.2f' % amount},
            'remittanceInformationUnstructured': purpose or '',
        }

    def initiate_payment(self, payer_iban, creditor_name, creditor_iban,
                         amount, currency='UAH', purpose=''):
        """Ініціювати платіж (PISP). Потребує чинної згоди та підпису SCA."""
        self.ensure_one()
        if self.provider != 'openbanking':
            raise UserError(_('Конфігурація не є Open Banking.'))
        if self._ob_is_mtls():
            raise UserError(_(
                'Payments over mTLS Open Banking are not supported yet.'))
        if not self.ob_base_url:
            raise UserError(_('Заповніть Base URL для Open Banking.'))
        token = self._ob_get_token()
        url = '%s/v1/payments/sepa-credit-transfers' % self.ob_base_url.rstrip('/')
        payload = self._ob_payment_payload(
            payer_iban, creditor_name, creditor_iban, amount, currency, purpose)
        resp = requests.post(url, headers=self._ob_headers(token),
                             json=payload, timeout=60)
        resp.raise_for_status()
        return resp.json()
