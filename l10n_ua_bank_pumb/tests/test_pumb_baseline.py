"""Фіксація поточної поведінки ПУМБ перед перенесенням у загальний провайдер (#755).

Ці тести описують, як модуль працює зараз. Після перенесення коду ПУМБ у
l10n_ua_bank_openbanking (ADR 0017) вони мають проходити без змін, окрім
явно позначених: test_file_then_api_duplicate_baseline фіксує дубль (2 рядки);
PR з l10n_ua_import_fp міняє очікування на 1.
"""

import base64
from datetime import date, timedelta
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .test_pumb import MODULE, OWN_IBAN, _make_cert, _response, _txn

# Валідний IBAN контрагента: l10n_ua_account_base перевіряє контрольну суму.
CLIENT_IBAN = 'UA403052990000026007891234567'

PUMB_FIELDS = (
    'pumb_environment', 'pumb_cert_file', 'pumb_cert_filename',
    'pumb_key_file', 'pumb_key_filename', 'pumb_key_password',
    'pumb_psu_id_type', 'pumb_psu_id', 'pumb_corporate_id',
    'pumb_account_iban', 'pumb_consent_days', 'pumb_frequency_per_day',
    'pumb_sandbox_consent_state', 'pumb_consent_id', 'pumb_consent_status',
    'pumb_consent_valid_to', 'pumb_authorisation_id', 'pumb_sca_status',
    'pumb_psu_message', 'pumb_account_resource_id',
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
        cls.config = cls.env['l10n_ua.bank.sync.config'].create({
            'name': 'PUMB base', 'provider': 'pumb',
            'journal_id': cls.journal.id,
            'pumb_environment': 'sandbox',
            'pumb_psu_id': OWN_IBAN,
            'pumb_cert_file': base64.b64encode(cls.cert_pem).decode(),
            'pumb_key_file': base64.b64encode(cls.key_pem).decode(),
        })
        cls.client = cls.env['res.partner'].create({'name': 'ТОВ Клієнт'})
        cls.env['res.partner.bank'].create({
            'account_number': CLIENT_IBAN, 'partner_id': cls.client.id})

    def _set_valid_consent(self):
        self.config.write({
            'pumb_consent_id': 'consent-1234567890',
            'pumb_consent_status': 'valid',
            'pumb_consent_valid_to': date.today() + timedelta(days=30),
            'pumb_account_resource_id': 'acc-1',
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

    # --- що має пережити міграцію pumb_* -> ob_* --------------------------
    def test_fields_and_provider_inventory(self):
        """Перелік полів і значення provider, які переносить міграція."""
        fields_ = self.env['l10n_ua.bank.sync.config']._fields
        for name in PUMB_FIELDS:
            self.assertIn(name, fields_, name)
        selection = dict(fields_['provider']._description_selection(self.env))
        self.assertIn('pumb', selection)

    def test_cert_and_key_stored_as_attachments(self):
        """Сертифікат і ключ — вкладення з res_field (міграція переносить їх)."""
        attachments = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'l10n_ua.bank.sync.config'),
            ('res_id', '=', self.config.id),
            ('res_field', 'in', ('pumb_cert_file', 'pumb_key_file')),
        ])
        self.assertEqual(sorted(attachments.mapped('res_field')),
                         ['pumb_cert_file', 'pumb_key_file'])
        cert = attachments.filtered(lambda a: a.res_field == 'pumb_cert_file')
        self.assertEqual(cert.raw.content, self.cert_pem)

    def test_secret_fields_restricted(self):
        fields_ = self.env['l10n_ua.bank.sync.config']._fields
        for name in ('pumb_cert_file', 'pumb_key_file', 'pumb_key_password'):
            self.assertEqual(fields_[name].groups,
                             'l10n_ua_account_base.group_ua_manager', name)

    # --- параметри з'єднання ----------------------------------------------
    def test_production_url_and_limits(self):
        self.config.pumb_environment = 'production'
        self.assertEqual(self.config._pumb_base_url(),
                         'https://open-api.pumb.ua/psd2/openbanking/v2')
        self.config.write({'pumb_consent_days': 500,
                           'pumb_frequency_per_day': 0})
        payload = self.config._pumb_consent_payload()
        self.assertEqual(payload['validTo'],
                         (date.today() + timedelta(days=90)).isoformat())
        self.assertEqual(payload['frequencyPerDay'], 4)
        self.assertEqual(payload['recurringIndicator'], 'true')

    def test_production_has_no_sandbox_header(self):
        self.config.pumb_environment = 'production'
        with self._patch(
                _response(201, {'consentId': 'c-1', 'consentStatus': 'received'}),
                _response(201, {'authorisationId': 'a-1', 'scaStatus': 'received'}),
        ) as req:
            self.config.action_pumb_create_consent()
        self.assertTrue(req.call_args_list[0].args[1].startswith(
            'https://open-api.pumb.ua/'))
        self.assertNotIn('Target-Consent-State',
                         req.call_args_list[1].kwargs['headers'])

    def test_corporate_psu_headers(self):
        self.config.write({'pumb_psu_id_type': 'LOGIN', 'pumb_psu_id': ' user1 ',
                           'pumb_corporate_id': 'ua09 3348 5100 0002 6200 4206 71357'})
        headers = self.config._pumb_psu_headers()
        self.assertEqual(headers['PSU-ID'], 'user1')
        self.assertEqual(headers['PSU-ID-Type'], 'LOGIN')
        self.assertEqual(headers['PSU-Corporate-ID'], OWN_IBAN)
        self.assertEqual(headers['PSU-Corporate-ID-Type'], 'IBAN')
        self.assertIn('PSU-IP-Address', headers)

    def test_account_iban_override(self):
        self.assertEqual(self.config._pumb_iban(), OWN_IBAN)
        self.config.pumb_account_iban = CLIENT_IBAN.lower()
        self.assertEqual(self.config._pumb_iban(), CLIENT_IBAN)

    def test_account_not_in_consent(self):
        self._set_valid_consent()
        with self._patch(_response(200, {'accounts': [
                {'resourceId': 'acc-9', 'iban': CLIENT_IBAN}]})):
            with self.assertRaisesRegex(Exception, CLIENT_IBAN):
                self.config._pumb_fetch_account_resource_id()

    # --- перевірка з'єднання ------------------------------------------------
    def test_test_connection_without_consent(self):
        with self._patch() as req:
            action = self.config.action_test_connection()
        req.assert_not_called()
        self.assertEqual(action['params']['type'], 'success')

    def test_test_connection_with_consent_refreshes(self):
        self.config.write({'pumb_consent_id': 'consent-1234567890',
                           'pumb_consent_status': 'received'})
        with self._patch(
                _response(200, {'consentStatus': 'valid', 'validTo': '2026-12-31'}),
                _response(200, {'accounts': [
                    {'resourceId': 'acc-7', 'iban': OWN_IBAN}]}),
        ):
            action = self.config.action_test_connection()
        self.assertEqual(action['params']['type'], 'success')
        self.assertEqual(self.config.pumb_account_resource_id, 'acc-7')

    # --- виписка ----------------------------------------------------------
    def test_fetch_refreshes_pending_consent(self):
        """Згода ще «received»: перед випискою оновлюємо статус у банку."""
        self.config.write({'pumb_consent_id': 'consent-1234567890',
                           'pumb_consent_status': 'received',
                           'pumb_consent_valid_to': date.today() + timedelta(days=5),
                           'pumb_account_resource_id': 'acc-1'})
        with self._patch(
                _response(200, {'consentStatus': 'valid'}),
                self._booked_response([_txn('r1', 5.0)]),
        ) as req:
            raw = self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 2))
        self.assertEqual(req.call_count, 2)
        self.assertEqual(self.config.pumb_consent_status, 'valid')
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
        self.assertEqual(statement.l10n_ua_source_ref, 'pumb')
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
            with self.assertRaisesRegex(UserError, 'PUMB API error 500: INTERNAL'):
                job.action_fetch()
        self.assertFalse(self.env['account.bank.statement'].search([
            ('journal_id', '=', self.journal.id)]))

    def test_file_then_api_duplicate_baseline(self):
        """Той самий рух спершу прийшов файлом, потім через API.

        BASELINE: зараз ключ дедупу — сирий id джерела (у файлі номер
        документа, в API transactionId), тому рядок дублюється: 2 рядки.
        PR з l10n_ua_import_fp (#755, ADR 0017) міняє очікування на 1.
        expectedFailure раннер Odoo не підтримує, тому фіксуємо явно.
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
        self.assertEqual(len(lines), 2)  # після import_fp: 1
