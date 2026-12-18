"""Міграція 20.0.2.0.0 (#755, ADR 0017): рахунок ПУМБ після -u той самий.

Відтворюємо стан бази до оновлення: колонки pumb_* (у справжній базі вони
лишаються після старої версії модуля), provider='pumb', сертифікат і ключ —
вкладення з res_field pumb_cert_file / pumb_key_file. Запускаємо pre- і
post-migrate і перевіряємо, що сертифікат, ключ, Consent-ID, статус і строк
згоди ті самі, а виписка на змодельованій відповіді дає ті самі рядки.
"""

import importlib.util
from datetime import date, timedelta
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization

from odoo.tests import TransactionCase, tagged
from odoo.tools.misc import file_path

from .test_pumb import MODULE, OTHER_IBAN, OWN_IBAN, _make_cert, _response, _txn

VERSION = '20.0.1.0.0'

OLD_COLUMNS = (
    ('pumb_environment', 'varchar'), ('pumb_cert_filename', 'varchar'),
    ('pumb_key_filename', 'varchar'), ('pumb_key_password', 'varchar'),
    ('pumb_psu_id_type', 'varchar'), ('pumb_psu_id', 'varchar'),
    ('pumb_corporate_id', 'varchar'), ('pumb_account_iban', 'varchar'),
    ('pumb_consent_days', 'int4'), ('pumb_frequency_per_day', 'int4'),
    ('pumb_sandbox_consent_state', 'varchar'), ('pumb_consent_id', 'varchar'),
    ('pumb_consent_status', 'varchar'), ('pumb_consent_valid_to', 'date'),
    ('pumb_authorisation_id', 'varchar'), ('pumb_sca_status', 'varchar'),
    ('pumb_psu_message', 'varchar'), ('pumb_account_resource_id', 'varchar'),
)


def _load_script(name):
    path = file_path('l10n_ua_bank_pumb/migrations/20.0.2.0.0/%s.py' % name)
    spec = importlib.util.spec_from_file_location('pumb_mig_%s' % name.replace('-', '_'), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged('post_install', '-at_install')
class TestPumbMigration(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        key, cert = _make_cert()
        cls.cert_pem = cert.public_bytes(serialization.Encoding.PEM)
        cls.key_pem = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption())
        # Зашифрований ключ: заодно перевіряємо, що пароль пережив міграцію.
        cls.key_encrypted = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(b'k-pass'))
        bank_account = cls.env['res.partner.bank'].create({
            'account_number': OWN_IBAN,
            'partner_id': cls.env.company.partner_id.id})
        uah = cls.env.ref('base.UAH')
        uah.active = True
        cls.journal = cls.env['account.journal'].create({
            'name': 'PUMB mig', 'type': 'bank', 'code': 'PMBM',
            'bank_account_id': bank_account.id, 'currency_id': uah.id,
            'company_id': cls.env.company.id})
        cls.pre = _load_script('pre-migrate')
        cls.post = _load_script('post-migrate')

    def _old_state(self, consent_status='valid'):
        """Конфіг ПУМБ так, як його лишила версія 20.0.1.0.0."""
        cr = self.env.cr
        for column, sql_type in OLD_COLUMNS:
            cr.execute('ALTER TABLE l10n_ua_bank_sync_config '
                       'ADD COLUMN IF NOT EXISTS %s %s' % (column, sql_type))
        config = self.env['l10n_ua.bank.sync.config'].create({
            'name': 'PUMB old', 'provider': 'pumb',
            'journal_id': self.journal.id})
        self.valid_to = date.today() + timedelta(days=60)
        cr.execute("""
            UPDATE l10n_ua_bank_sync_config SET
                pumb_environment = 'production',
                pumb_cert_filename = 'qwac.pem', pumb_key_filename = 'qwac.key',
                pumb_key_password = 'k-pass',
                pumb_psu_id_type = 'LOGIN', pumb_psu_id = 'corp-user',
                pumb_corporate_id = %s, pumb_account_iban = %s,
                pumb_consent_days = 60, pumb_frequency_per_day = 2,
                pumb_sandbox_consent_state = 'rejected',
                pumb_consent_id = 'consent-PUMB-1', pumb_consent_status = %s,
                pumb_consent_valid_to = %s, pumb_authorisation_id = 'auth-1',
                pumb_sca_status = 'finalised', pumb_psu_message = 'OK',
                pumb_account_resource_id = 'acc-1'
             WHERE id = %s
        """, (OWN_IBAN, OWN_IBAN, consent_status, self.valid_to, config.id))
        attachments = self.env['ir.attachment'].sudo()
        for field, raw in (('pumb_cert_file', self.cert_pem),
                           ('pumb_key_file', self.key_encrypted)):
            attachments.create({
                'name': field, 'raw': raw,
                'res_model': 'l10n_ua.bank.sync.config',
                'res_id': config.id, 'res_field': field})
        self.env.invalidate_all()
        return config

    def _migrate(self):
        self.pre.migrate(self.env.cr, VERSION)
        self.post.migrate(self.env.cr, VERSION)
        self.env.invalidate_all()

    def test_migration_keeps_certificate_key_and_consent(self):
        config = self._old_state()
        self._migrate()

        profile = self.env.ref('l10n_ua_bank_pumb.bank_profile_pumb')
        self.assertEqual(config.provider, 'openbanking')
        self.assertEqual(config.channel, 'api')
        self.assertEqual(config.bank_profile_id, profile)
        self.assertTrue(config._ob_is_mtls())
        config = config.sudo()
        self.assertEqual(config.ob_environment, 'production')
        self.assertEqual(config.ob_cert_filename, 'qwac.pem')
        self.assertEqual(config.ob_key_filename, 'qwac.key')
        self.assertEqual(config.ob_key_password, 'k-pass')
        self.assertEqual(config.ob_psu_id_type, 'LOGIN')
        self.assertEqual(config.ob_psu_id, 'corp-user')
        self.assertEqual(config.ob_corporate_id, OWN_IBAN)
        self.assertEqual(config.ob_account_iban, OWN_IBAN)
        self.assertEqual(config.ob_consent_days, 60)
        self.assertEqual(config.ob_frequency_per_day, 2)
        self.assertEqual(config.ob_sandbox_consent_state, 'rejected')
        self.assertEqual(config.ob_consent_id, 'consent-PUMB-1')
        self.assertEqual(config.ob_consent_status, 'valid')
        self.assertEqual(config.ob_consent_valid_until, self.valid_to)
        self.assertEqual(config.ob_authorisation_id, 'auth-1')
        self.assertEqual(config.ob_sca_status, 'finalised')
        self.assertEqual(config.ob_psu_message, 'OK')
        self.assertEqual(config.ob_account_resource_id, 'acc-1')

        # Сертифікат і ключ — ті самі вкладення, тепер у полях Open Banking.
        self.assertFalse(self.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'l10n_ua.bank.sync.config'),
            ('res_id', '=', config.id),
            ('res_field', 'in', ('pumb_cert_file', 'pumb_key_file'))]))
        cert, key = config._ob_pem_material()
        self.assertEqual(cert, self.cert_pem)
        self.assertEqual(key, self.key_pem)

    def test_migrated_account_fetches_same_lines(self):
        """Після -u виписка йде на production ПУМБ з тим самим Consent-ID."""
        config = self._old_state()
        self._migrate()
        job = self.env['l10n_ua.bank.sync.job'].create({
            'config_id': config.id,
            'date_from': date(2026, 9, 1), 'date_to': date(2026, 9, 10)})
        booked = [
            _txn('m1', 1200.0, debtorAccount=OTHER_IBAN, creditorAccount=OWN_IBAN,
                 debtor={'name': 'ТОВ Клієнт'}),
            _txn('m2', 300.0, debtorAccount=OWN_IBAN, creditorAccount=OTHER_IBAN,
                 creditor={'name': 'ТОВ Постачальник'}),
        ]
        with patch('%s.requests.request' % MODULE, side_effect=[
                _response(200, {'account': {'iban': OWN_IBAN},
                                'transactions': {'booked': booked}})]) as req:
            job.action_fetch()
        call = req.call_args
        self.assertEqual(call.args[1],
                         'https://open-api.pumb.ua/psd2/openbanking/v2'
                         '/accounts/acc-1/transactions')
        self.assertEqual(call.kwargs['headers']['Consent-ID'], 'consent-PUMB-1')
        self.assertEqual(job.state, 'done')
        self.assertEqual(sorted(job.bank_statement_id.line_ids.mapped('amount')),
                         [-300.0, 1200.0])

    def test_migration_is_idempotent_and_skips_others(self):
        config = self._old_state(consent_status='received')
        other = self.env['l10n_ua.bank.sync.config'].create({
            'name': 'Manual', 'provider': 'manual', 'journal_id': self.journal.id})
        self._migrate()
        self.assertEqual(config.ob_consent_status, 'received')
        self.assertEqual(other.provider, 'manual')
        self.assertFalse(other.bank_profile_id)
        # Другий запуск: provider уже не 'pumb', нічого не змінюється.
        self.env.cr.execute(
            "UPDATE l10n_ua_bank_sync_config SET pumb_consent_id = 'changed' "
            "WHERE id = %s", (config.id,))
        self._migrate()
        self.assertEqual(config.ob_consent_id, 'consent-PUMB-1')

    def test_fresh_install_noop(self):
        """Без версії (нове встановлення) міграція нічого не робить."""
        config = self._old_state()
        self.pre.migrate(self.env.cr, None)
        self.post.migrate(self.env.cr, None)
        self.env.invalidate_all()
        self.assertEqual(config.provider, 'pumb')
