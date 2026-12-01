"""Open Banking НБУ: mTLS QWAC + згода, параметри з профілю банку (#755, ADR 0017).

Мок API банку, справжні (самопідписані) сертифікати. Поведінка — та сама, що
в l10n_ua_bank_pumb (тести test_pumb_baseline), але адреси й ліміти беруться
з профілю банку, а не з констант модуля.
"""

import base64
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

MODULE = 'odoo.addons.l10n_ua_bank_openbanking.models.l10n_ua_bank_openbanking_config'
OWN_IBAN = 'UA093348510000026200420671357'
CLIENT_IBAN = 'UA213223130000026007233566001'
SANDBOX = 'https://sandbox.bank.example/psd2/v2'
PRODUCTION = 'https://api.bank.example/psd2/v2'
MANAGER = 'l10n_ua_account_base.group_ua_manager'


def _make_cert():
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'TPP Test')])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now).not_valid_after(now + timedelta(days=1))
            .sign(key, hashes.SHA256()))
    return key, cert


def _response(status=200, json_data=None):
    resp = MagicMock()
    resp.status_code = status
    resp.content = b'{}' if json_data is not None else b''
    resp.text = str(json_data)
    resp.json.return_value = json_data
    return resp


def _txn(tid, amount, **extra):
    vals = {'transactionId': tid, 'bookingDate': '2026-09-01',
            'transactionAmount': {'amount': amount, 'currency': 'UAH'}}
    vals.update(extra)
    return vals


@tagged('post_install', '-at_install')
class TestOpenBankingMtls(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        key, cert = _make_cert()
        cls.cert_pem = cert.public_bytes(serialization.Encoding.PEM)
        cls.key_pem = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption())
        bank = cls.env['l10n_ua.bank'].create({
            'name': 'Test Open Bank', 'mfo': '399990'})
        cls.profile = cls.env['l10n_ua.bank.profile'].create({
            'name': 'Test Open Bank', 'bank_id': bank.id,
            'channel_api': True,
            'ob_auth_mode': 'mtls_qwac_sca',
            'ob_url_sandbox': SANDBOX,
            'ob_url_production': PRODUCTION,
            'ob_max_days': 31, 'ob_consent_max_days': 90,
            'ob_max_frequency': 4, 'ob_page_limit': 2, 'ob_max_pages': 5,
            'ob_currencies': 'UAH,USD',
            'ob_sandbox_header': True,
            'ob_app_name': 'Test Bank Online',
        })
        bank_account = cls.env['res.partner.bank'].create({
            'account_number': OWN_IBAN,
            'partner_id': cls.env.company.partner_id.id})
        uah = cls.env.ref('base.UAH')
        uah.active = True
        cls.journal = cls.env['account.journal'].create({
            'name': 'OB mTLS', 'type': 'bank', 'code': 'OBMT',
            'bank_account_id': bank_account.id, 'currency_id': uah.id,
            'company_id': cls.env.company.id})
        cls.config = cls.env['l10n_ua.bank.sync.config'].create({
            'name': 'OB mTLS', 'provider': 'openbanking',
            'journal_id': cls.journal.id,
            'bank_profile_id': cls.profile.id, 'channel': 'api',
            'ob_environment': 'sandbox',
            'ob_psu_id': OWN_IBAN,
            'ob_cert_file': base64.b64encode(cls.cert_pem).decode(),
            'ob_key_file': base64.b64encode(cls.key_pem).decode(),
        })
        cls.client = cls.env['res.partner'].create({'name': 'ТОВ Клієнт'})
        cls.env['res.partner.bank'].create({
            'account_number': CLIENT_IBAN, 'partner_id': cls.client.id})

    def _set_valid_consent(self):
        self.config.write({
            'ob_consent_id': 'consent-1',
            'ob_consent_status': 'valid',
            'ob_consent_valid_until': date.today() + timedelta(days=30),
            'ob_account_resource_id': 'acc-1',
        })

    def _patch(self, *responses):
        return patch('%s.requests.request' % MODULE, side_effect=list(responses))

    def _booked(self, booked):
        return _response(200, {'account': {'iban': OWN_IBAN},
                               'transactions': {'booked': booked}})

    def _job(self):
        return self.env['l10n_ua.bank.sync.job'].create({
            'config_id': self.config.id,
            'date_from': date(2026, 9, 1), 'date_to': date(2026, 9, 10)})

    # --- режим і канал ----------------------------------------------------
    def test_api_channel_selects_openbanking_and_mtls(self):
        self.assertEqual(
            self.config._l10n_ua_channel_provider('api'), 'openbanking')
        self.assertEqual(self.config.ob_auth_mode, 'mtls_qwac_sca')

    def test_no_profile_stays_oauth2(self):
        other = self.env['l10n_ua.bank.sync.config'].create({
            'name': 'OAuth', 'provider': 'openbanking',
            'journal_id': self.journal.id})
        self.assertEqual(other.ob_auth_mode, 'oauth2')

    # --- секрети ----------------------------------------------------------
    def test_secret_fields_restricted(self):
        fields_ = self.env['l10n_ua.bank.sync.config']._fields
        for name in ('ob_client_secret', 'ob_cert_file', 'ob_key_file',
                     'ob_key_password'):
            self.assertEqual(fields_[name].groups, MANAGER, name)
        profile_fields = self.env['l10n_ua.bank.profile']._fields
        for name in profile_fields:
            self.assertNotIn('secret', name)
            self.assertNotIn('cert', name)
            self.assertNotIn('consent_id', name)

    def test_cert_and_key_stored_as_attachments(self):
        atts = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'l10n_ua.bank.sync.config'),
            ('res_id', '=', self.config.id),
            ('res_field', 'in', ('ob_cert_file', 'ob_key_file'))])
        self.assertEqual(set(atts.mapped('res_field')),
                         {'ob_cert_file', 'ob_key_file'})

    # --- профіль: адреси й ліміти ----------------------------------------
    def test_url_from_profile_environment(self):
        self.assertEqual(self.config._ob_api_url(), SANDBOX)
        self.config.ob_environment = 'production'
        self.assertEqual(self.config._ob_api_url(), PRODUCTION)

    def test_profile_change_applies_at_runtime(self):
        """Параметри не копіюються в конфіг: зміна профілю діє одразу."""
        self.profile.ob_url_sandbox = 'https://new.bank.example/v3/'
        self.assertEqual(self.config._ob_api_url(),
                         'https://new.bank.example/v3')

    def test_missing_url_raises(self):
        self.profile.ob_url_production = False
        self.config.ob_environment = 'production'
        with self.assertRaises(UserError):
            self.config._ob_api_url()

    def test_consent_payload_limits_from_profile(self):
        self.config.write({'ob_consent_days': 200, 'ob_frequency_per_day': 9})
        payload = self.config._ob_consent_payload()
        self.assertEqual(payload['frequencyPerDay'], 4)
        self.assertEqual(payload['validTo'],
                         (date.today() + timedelta(days=90)).isoformat())
        self.assertEqual(payload['access']['payments'][0]['account'],
                         {'iban': OWN_IBAN, 'currency': 'UAH'})
        self.profile.ob_consent_max_days = 30
        self.assertEqual(self.config._ob_consent_payload()['validTo'],
                         (date.today() + timedelta(days=30)).isoformat())

    def test_currency_not_in_profile_raises(self):
        self.profile.ob_currencies = 'USD'
        with self.assertRaises(UserError):
            self.config._ob_consent_payload()

    def test_max_days_from_profile(self):
        self._set_valid_consent()
        self.profile.ob_max_days = 10
        with self.assertRaises(UserError):
            self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 20))

    # --- згода ------------------------------------------------------------
    def test_create_consent_sandbox_header_and_state(self):
        with self._patch(
                _response(201, {'consentId': 'c-new', 'consentStatus': 'received'}),
                _response(201, {'authorisationId': 'a-1', 'scaStatus': 'received'}),
        ) as req:
            self.config.action_ob_create_consent()
        create_call, auth_call = req.call_args_list
        self.assertEqual(create_call.args[1], SANDBOX + '/consents/account-access')
        self.assertEqual(create_call.kwargs['headers']['PSU-ID'], OWN_IBAN)
        self.assertTrue(create_call.kwargs['cert'])
        self.assertEqual(auth_call.kwargs['headers']['Target-Consent-State'], 'valid')
        self.assertEqual(self.config.ob_consent_id, 'c-new')
        self.assertEqual(self.config.ob_consent_status, 'received')
        self.assertEqual(self.config.ob_authorisation_id, 'a-1')
        self.assertIn('Test Bank Online', self.config.ob_psu_message)

    def test_create_consent_no_sandbox_header_without_profile_flag(self):
        self.profile.ob_sandbox_header = False
        with self._patch(
                _response(201, {'consentId': 'c-new'}),
                _response(201, {'authorisationId': 'a-1'}),
        ) as req:
            self.config.action_ob_create_consent()
        self.assertNotIn('Target-Consent-State',
                         req.call_args_list[1].kwargs['headers'])

    def test_corporate_psu_headers(self):
        self.config.ob_corporate_id = 'ua21 3223 1300 0002 6007 2335 6600 1'
        headers = self.config._ob_psu_headers()
        self.assertEqual(headers['PSU-Corporate-ID'], CLIENT_IBAN)
        self.assertEqual(headers['PSU-Corporate-ID-Type'], 'IBAN')

    def test_refresh_consent_fetches_account_id(self):
        self.config.write({'ob_consent_id': 'c-1', 'ob_consent_status': 'received'})
        with self._patch(
                _response(200, {'consentStatus': 'valid', 'validTo': '2026-12-31'}),
                _response(200, {'accounts': [
                    {'iban': OWN_IBAN, 'resourceId': 'res-9'}]})):
            self.config.action_ob_refresh_consent()
        self.assertEqual(self.config.ob_consent_status, 'valid')
        self.assertEqual(self.config.ob_consent_valid_until, date(2026, 12, 31))
        self.assertEqual(self.config.ob_account_resource_id, 'res-9')

    def test_revoke_consent_clears_state(self):
        self._set_valid_consent()
        with self._patch(_response(204)) as req:
            self.config.action_ob_revoke_consent()
        self.assertEqual(req.call_args.args[0], 'DELETE')
        self.assertFalse(self.config.ob_consent_id)
        self.assertEqual(self.config.ob_consent_status, 'terminatedByTpp')

    def test_expired_consent_raises(self):
        self._set_valid_consent()
        self.config.ob_consent_valid_until = date.today() - timedelta(days=1)
        with self.assertRaises(UserError):
            self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 10))

    def test_consent_error_code_message(self):
        self._set_valid_consent()
        with self._patch(_response(401, {'apiClientMessages': [
                {'code': 'CONSENT_EXPIRED', 'text': 'expired'}]})):
            with self.assertRaisesRegex(UserError, 'consent is not valid'):
                self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 10))

    def test_rate_limit_message_uses_profile(self):
        self._set_valid_consent()
        with self._patch(_response(429, {})):
            with self.assertRaisesRegex(UserError, 'up to 4 requests'):
                self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 10))

    def test_test_connection_without_consent_checks_cert(self):
        with self._patch() as req:
            action = self.config.action_test_connection()
        req.assert_not_called()
        self.assertEqual(action['params']['type'], 'success')

    def test_bad_cert_raises(self):
        self.config.ob_cert_file = base64.b64encode(b'not a cert').decode()
        with self.assertRaises(UserError):
            self.config.action_test_connection()

    # --- виписка ----------------------------------------------------------
    def test_fetch_paginates_with_profile_page_limit(self):
        self._set_valid_consent()
        with self._patch(
                self._booked([_txn('p1', 1.0), _txn('p2', 2.0)]),
                self._booked([_txn('p3', 3.0)])) as req:
            raw = self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 10))
        self.assertEqual(req.call_count, 2)
        self.assertEqual(req.call_args_list[1].kwargs['params']['offset'], 2)
        self.assertEqual(req.call_args_list[0].kwargs['headers']['Consent-ID'],
                         'consent-1')
        self.assertEqual(len(raw['booked']), 3)
        self.assertEqual(raw['iban'], OWN_IBAN)

    def test_fetch_refreshes_pending_consent(self):
        self._set_valid_consent()
        self.config.ob_consent_status = 'received'
        with self._patch(
                _response(200, {'consentStatus': 'valid'}),
                self._booked([])):
            self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 10))
        self.assertEqual(self.config.ob_consent_status, 'valid')

    def test_parse_unsigned_outgoing_and_string_accounts(self):
        """Формат ПУМБ: рахунки рядком, назва в обʼєкті, сума без знака."""
        raw = {'iban': OWN_IBAN, 'booked': [
            _txn('o1', '1 056,50', debtorAccount=OWN_IBAN,
                 creditorAccount=CLIENT_IBAN, creditor={'name': 'ТОВ Клієнт'}),
            _txn('i1', 700, debtorAccount=CLIENT_IBAN, creditorAccount=OWN_IBAN,
                 debtor={'name': 'ТОВ Клієнт'},
                 remittanceInformationUnstructured='оплата'),
            _txn('z', 0),
        ]}
        out, inc = self.config._parse_transactions(raw)
        self.assertAlmostEqual(out['amount'], -1056.5)
        self.assertEqual(out['partner_iban'], CLIENT_IBAN)
        self.assertEqual(out['partner_name'], 'ТОВ Клієнт')
        self.assertAlmostEqual(inc['amount'], 700.0)
        self.assertEqual(inc['description'], 'оплата')

    def test_job_imports_lines_without_duplicates(self):
        self._set_valid_consent()
        booked = [_txn('L1', 700.0, debtorAccount=CLIENT_IBAN,
                       creditorAccount=OWN_IBAN, debtor={'name': 'ТОВ Клієнт'})]
        first = self._job()
        with self._patch(self._booked(booked)):
            first.action_fetch()
        line = first.bank_statement_id.line_ids
        self.assertEqual(len(line), 1)
        self.assertEqual(line.partner_id, self.client)
        self.assertEqual(first.bank_statement_id.l10n_ua_source_ref, 'openbanking')
        second = self._job()
        with self._patch(self._booked(booked)):
            second.action_fetch()
        self.assertEqual(second.imported_count, 0)

    def test_payment_not_supported_in_mtls(self):
        with self.assertRaises(UserError):
            self.config.initiate_payment('UA1', 'X', 'UA2', 10.0)
