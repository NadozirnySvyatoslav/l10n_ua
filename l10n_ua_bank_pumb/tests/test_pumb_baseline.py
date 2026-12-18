"""Поведінка ПУМБ до і після перенесення в загальний провайдер (#755).

Тести з PR #756 фіксували, як модуль працював до перенесення коду ПУМБ у
l10n_ua_bank_openbanking (ADR 0017). Після 20.0.2.0.0 сценарії й очікування
ті самі; змінилися лише імена полів (pumb_* -> ob_*, pumb_consent_valid_to
-> ob_consent_valid_until), методів (_pumb_* -> _ob_*) і provider
('pumb' -> 'openbanking' + профіль ПУМБ і канал «API»). Явно змінені:
- test_file_then_api_duplicate_baseline: до import_fp — 2 рядки, тепер 1;
- test_job_line_fields_and_partner: l10n_ua_source_ref тепер 'openbanking'.
"""

from datetime import date, timedelta
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .test_pumb import MODULE, OWN_IBAN, _make_cert, _pumb_config_vals, _response, _txn

# Валідний IBAN контрагента: l10n_ua_account_base перевіряє контрольну суму.
CLIENT_IBAN = 'UA403052990000026007891234567'

# Поля ПУМБ до 20.0.2.0.0 -> поля Open Banking, куди їх переносить міграція.
MIGRATED_FIELDS = (
    'ob_environment', 'ob_cert_file', 'ob_cert_filename',
    'ob_key_file', 'ob_key_filename', 'ob_key_password',
    'ob_psu_id_type', 'ob_psu_id', 'ob_corporate_id',
    'ob_account_iban', 'ob_consent_days', 'ob_frequency_per_day',
    'ob_sandbox_consent_state', 'ob_consent_id', 'ob_consent_status',
    'ob_consent_valid_until', 'ob_authorisation_id', 'ob_sca_status',
    'ob_psu_message', 'ob_account_resource_id',
)


@tagged('post_install', '-at_install')
class TestPumbBaseline(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        key, cert = _make_cert()
        cls.cert_pem = cert.public_bytes(serialization.Encoding.PEM)
        cls.key_pem = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption())
        bank_account = cls.env['res.partner.bank'].create({
            'account_number': OWN_IBAN,
            'partner_id': cls.env.company.partner_id.id})
        uah = cls.env.ref('base.UAH')
        uah.active = True
        cls.journal = cls.env['account.journal'].create({
            'name': 'PUMB base', 'type': 'bank', 'code': 'PMBB',
            'bank_account_id': bank_account.id, 'currency_id': uah.id,
            'company_id': cls.env.company.id})
        cls.config = cls.env['l10n_ua.bank.sync.config'].create(
            _pumb_config_vals(cls.env, cls.journal, cls.cert_pem, cls.key_pem,
                              name='PUMB base'))
        cls.client = cls.env['res.partner'].create({'name': 'ТОВ Клієнт'})
        cls.env['res.partner.bank'].create({
            'account_number': CLIENT_IBAN, 'partner_id': cls.client.id})

    def _set_valid_consent(self):
        self.config.write({
            'ob_consent_id': 'consent-1234567890',
            'ob_consent_status': 'valid',
            'ob_consent_valid_until': date.today() + timedelta(days=30),
            'ob_account_resource_id': 'acc-1',
        })

    def _patch(self, *responses):
        return patch('%s.requests.request' % MODULE, side_effect=list(responses))

    def _job(self, date_from=date(2026, 9, 1), date_to=date(2026, 9, 10)):
        return self.env['l10n_ua.bank.sync.job'].create({
            'config_id': self.config.id,
            'date_from': date_from, 'date_to': date_to})

    def _booked_response(self, booked):
        return _response(200, {'account': {'iban': OWN_IBAN},
                               'transactions': {'booked': booked}})

    # --- що пережило міграцію pumb_* -> ob_* -------------------------------
    def test_fields_and_provider_inventory(self):
        """Поля, у які міграція переносить pumb_*, і застаріле 'pumb'."""
        fields_ = self.env['l10n_ua.bank.sync.config']._fields
        for name in MIGRATED_FIELDS:
            self.assertIn(name, fields_, name)
        self.assertFalse([name for name in fields_ if name.startswith('pumb_')])
        selection = dict(fields_['provider']._description_selection(self.env))
        self.assertIn('pumb', selection)
        self.assertIn('openbanking', selection)

    def test_cert_and_key_stored_as_attachments(self):
        """Сертифікат і ключ — вкладення з res_field (міграція переносить їх)."""
        attachments = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'l10n_ua.bank.sync.config'),
            ('res_id', '=', self.config.id),
            ('res_field', 'in', ('ob_cert_file', 'ob_key_file')),
        ])
        self.assertEqual(sorted(attachments.mapped('res_field')),
                         ['ob_cert_file', 'ob_key_file'])
        cert = attachments.filtered(lambda a: a.res_field == 'ob_cert_file')
        self.assertEqual(cert.raw.content, self.cert_pem)

    def test_secret_fields_restricted(self):
        fields_ = self.env['l10n_ua.bank.sync.config']._fields
        for name in ('ob_cert_file', 'ob_key_file', 'ob_key_password'):
            self.assertEqual(fields_[name].groups,
                             'l10n_ua_account_base.group_ua_manager', name)

    # --- параметри з'єднання ----------------------------------------------
    def test_production_url_and_limits(self):
        self.config.ob_environment = 'production'
        self.assertEqual(self.config._ob_api_url(),
                         'https://open-api.pumb.ua/psd2/openbanking/v2')
        self.config.write({'ob_consent_days': 500,
                           'ob_frequency_per_day': 0})
        payload = self.config._ob_consent_payload()
        self.assertEqual(payload['validTo'],
                         (date.today() + timedelta(days=90)).isoformat())
        self.assertEqual(payload['frequencyPerDay'], 4)
        self.assertEqual(payload['recurringIndicator'], 'true')

    def test_production_has_no_sandbox_header(self):
        self.config.ob_environment = 'production'
        with self._patch(
                _response(201, {'consentId': 'c-1', 'consentStatus': 'received'}),
                _response(201, {'authorisationId': 'a-1', 'scaStatus': 'received'}),
        ) as req:
            self.config.action_ob_create_consent()
        self.assertTrue(req.call_args_list[0].args[1].startswith(
            'https://open-api.pumb.ua/'))
        self.assertNotIn('Target-Consent-State',
                         req.call_args_list[1].kwargs['headers'])

    def test_corporate_psu_headers(self):
        self.config.write({'ob_psu_id_type': 'LOGIN', 'ob_psu_id': ' user1 ',
                           'ob_corporate_id': 'ua09 3348 5100 0002 6200 4206 71357'})
        headers = self.config._ob_psu_headers()
        self.assertEqual(headers['PSU-ID'], 'user1')
        self.assertEqual(headers['PSU-ID-Type'], 'LOGIN')
        self.assertEqual(headers['PSU-Corporate-ID'], OWN_IBAN)
        self.assertEqual(headers['PSU-Corporate-ID-Type'], 'IBAN')
        self.assertIn('PSU-IP-Address', headers)

    def test_account_iban_override(self):
        self.assertEqual(self.config._ob_iban(), OWN_IBAN)
        self.config.ob_account_iban = CLIENT_IBAN.lower()
        self.assertEqual(self.config._ob_iban(), CLIENT_IBAN)

    def test_account_not_in_consent(self):
        self._set_valid_consent()
        with self._patch(_response(200, {'accounts': [
                {'resourceId': 'acc-9', 'iban': CLIENT_IBAN}]})):
            with self.assertRaisesRegex(Exception, CLIENT_IBAN):
                self.config._ob_fetch_account_resource_id()

    # --- перевірка з'єднання ------------------------------------------------
    def test_test_connection_without_consent(self):
        with self._patch() as req:
            action = self.config.action_test_connection()
        req.assert_not_called()
        self.assertEqual(action['params']['type'], 'success')

    def test_test_connection_with_consent_refreshes(self):
        self.config.write({'ob_consent_id': 'consent-1234567890',
                           'ob_consent_status': 'received'})
        with self._patch(
                _response(200, {'consentStatus': 'valid', 'validTo': '2026-12-31'}),
                _response(200, {'accounts': [
                    {'resourceId': 'acc-7', 'iban': OWN_IBAN}]}),
        ):
            action = self.config.action_test_connection()
        self.assertEqual(action['params']['type'], 'success')
        self.assertEqual(self.config.ob_account_resource_id, 'acc-7')

    # --- виписка ----------------------------------------------------------
    def test_fetch_refreshes_pending_consent(self):
        """Згода ще «received»: перед випискою оновлюємо статус у банку."""
        self.config.write({'ob_consent_id': 'consent-1234567890',
                           'ob_consent_status': 'received',
                           'ob_consent_valid_until': date.today() + timedelta(days=5),
                           'ob_account_resource_id': 'acc-1'})
        with self._patch(
                _response(200, {'consentStatus': 'valid'}),
                self._booked_response([_txn('r1', 5.0)]),
        ) as req:
            raw = self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 2))
        self.assertEqual(req.call_count, 2)
        self.assertEqual(self.config.ob_consent_status, 'valid')
        self.assertEqual(len(raw['booked']), 1)
        self.assertEqual(raw['api_type'], 'transactions')
        self.assertEqual(raw['account_resource_id'], 'acc-1')

    def test_fetch_31_days_allowed(self):
        self._set_valid_consent()
        with self._patch(self._booked_response([])):
            raw = self.config._fetch_from_bank(date(2026, 8, 1), date(2026, 9, 1))
        self.assertEqual(raw['booked'], [])

    def test_job_line_fields_and_partner(self):
        self._set_valid_consent()
        job = self._job()
        with self._patch(self._booked_response([
                _txn('L1', 700.0, debtorAccount=CLIENT_IBAN, creditorAccount=OWN_IBAN,
                     debtor={'name': 'ТОВ Клієнт'},
                     remittanceInformationUnstructured='оплата №5')])):
            job.action_fetch()
        line = job.bank_statement_id.line_ids
        self.assertEqual(len(line), 1)
        self.assertEqual(line.l10n_ua_import_uid, 'L1')
        self.assertEqual(line.partner_id, self.client)
        self.assertEqual(line.account_number, CLIENT_IBAN)
        self.assertEqual(line.payment_ref, 'оплата №5')
        self.assertEqual(line.date, date(2026, 9, 1))
        statement = job.bank_statement_id
        self.assertEqual(statement.l10n_ua_source_type, 'api')
        self.assertEqual(statement.l10n_ua_source_ref, 'openbanking')
        self.assertFalse(statement.l10n_ua_balance_verified)

    def test_repeat_api_import_no_duplicates(self):
        """Повторна синхронізація того самого періоду не дублює рядки."""
        self._set_valid_consent()
        booked = [_txn('d1', 100.0), _txn('d2', -40.0)]
        first = self._job()
        with self._patch(self._booked_response(booked)):
            first.action_fetch()
        self.assertEqual(first.imported_count, 2)
        second = self._job()
        with self._patch(self._booked_response(booked + [_txn('d3', 7.0)])):
            second.action_fetch()
        self.assertEqual(second.state, 'done')
        self.assertEqual(second.imported_count, 1)
        self.assertEqual(second.bank_statement_id.line_ids.l10n_ua_import_uid, 'd3')
        lines = self.env['account.bank.statement.line'].search([
            ('journal_id', '=', self.journal.id)])
        self.assertEqual(len(lines), 3)

    def test_job_api_error_raised(self):
        self._set_valid_consent()
        job = self._job()
        with self._patch(_response(500, {'apiClientMessages': [
                {'code': 'INTERNAL', 'text': 'boom'}]})):
            with self.assertRaisesRegex(UserError, 'ПУМБ API error 500: INTERNAL'):
                job.action_fetch()
        self.assertFalse(self.env['account.bank.statement'].search([
            ('journal_id', '=', self.journal.id)]))

    def test_file_then_api_duplicate_baseline(self):
        """Той самий рух спершу прийшов файлом, потім через API.

        До #755 ключем дедупу був лише сирий id джерела (у файлі номер
        документа, в API transactionId), і рядок дублювався. Спільний ключ
        l10n_ua_import_fp (ADR 0017) лишає 1 рядок.
        """
        self._set_valid_consent()
        file_job = self._job()
        file_job._create_native_statement([{
            'id': '101', 'date': '2026-09-01', 'amount': 2500.5,
            'description': 'оплата за рахунком', 'partner_name': 'ТОВ Клієнт',
            'partner_iban': CLIENT_IBAN, 'partner_edrpou': '',
        }])
        api_job = self._job()
        with self._patch(self._booked_response([
                _txn('TX-9f1', 2500.5, debtorAccount=CLIENT_IBAN,
                     creditorAccount=OWN_IBAN, debtor={'name': 'ТОВ Клієнт'},
                     remittanceInformationUnstructured='оплата за рахунком')])):
            api_job.action_fetch()
        lines = self.env['account.bank.statement.line'].search([
            ('journal_id', '=', self.journal.id)])
        self.assertEqual(len(lines), 1)  # спільний ключ l10n_ua_import_fp
