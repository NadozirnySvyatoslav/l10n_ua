"""Профіль банку, канал обміну і спільний ключ дедупу import_fp (ADR 0017, #755)."""

import hashlib
import importlib.util
import os

from odoo.exceptions import ValidationError
from odoo.tests import Form, TransactionCase, tagged

# Валідний IBAN ПриватБанку (МФО 305299).
PRIVAT_IBAN = 'UA403052990000026007891234567'
CLIENT_IBAN = 'UA213223130000026007233566001'


def _load_post_migrate():
    path = os.path.join(os.path.dirname(__file__), '..', 'migrations',
                        '20.0.1.3.0', 'post-migrate.py')
    spec = importlib.util.spec_from_file_location('l10n_ua_bank_sync_pm_fp', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged('post_install', '-at_install')
class TestBankProfile(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.privat = cls.env.ref('l10n_ua_account_base.bank_privatbank')
        cls.profile = cls.env['l10n_ua.bank.profile'].create({
            'name': 'Privat test', 'bank_id': cls.privat.id,
            'channel_file': True, 'channel_api': False})
        own = cls.env['res.partner.bank'].create({
            'account_number': PRIVAT_IBAN,
            'partner_id': cls.env.company.partner_id.id})
        cls.journal = cls.env['account.journal'].create({
            'name': 'Profile bank', 'type': 'bank', 'code': 'PRFB',
            'bank_account_id': own.id, 'company_id': cls.env.company.id})
        cls.config = cls.env['l10n_ua.bank.sync.config'].create({
            'name': 'Profile', 'provider': 'manual',
            'journal_id': cls.journal.id})

    def _job(self):
        return self.env['l10n_ua.bank.sync.job'].create({
            'config_id': self.config.id,
            'date_from': '2026-09-01', 'date_to': '2026-09-10'})

    def _lines(self):
        return self.env['account.bank.statement.line'].search([
            ('journal_id', '=', self.journal.id)])

    @staticmethod
    def _tx(uid, amount=2500.5, date='2026-09-01', iban=CLIENT_IBAN):
        return {'id': uid, 'date': date, 'amount': amount,
                'description': 'оплата', 'partner_name': 'ТОВ Клієнт',
                'partner_iban': iban}

    # --- профіль і канал -------------------------------------------------
    def test_profile_found_by_journal_mfo(self):
        found = self.env['l10n_ua.bank.profile']._l10n_ua_profile_for_journal(
            self.journal)
        self.assertEqual(found, self.profile)
        self.assertEqual(self.profile.mfo, '305299')

    def test_onchange_journal_sets_profile_and_channel(self):
        form = Form(self.env['l10n_ua.bank.sync.config'])
        form.name = 'New'
        form.journal_id = self.journal
        self.assertEqual(form.bank_profile_id, self.profile)
        self.assertEqual(form.channel, 'file')

    def test_unsupported_channel_rejected(self):
        with self.assertRaises(ValidationError):
            self.config.write({'bank_profile_id': self.profile.id,
                               'channel': 'api'})

    def test_channel_without_profile_rejected(self):
        with self.assertRaises(ValidationError):
            self.config.write({'channel': 'file'})

    # --- import_fp ------------------------------------------------------
    def test_same_movement_other_channel_not_duplicated(self):
        """Рух прийшов файлом (№ документа), потім API (transactionId)."""
        self._job()._create_native_statement([self._tx('101')])
        stmt = self._job()._create_native_statement([self._tx('TX-9f1')])
        self.assertFalse(stmt)
        self.assertEqual(len(self._lines()), 1)
        # І навпаки: спершу API, потім файл.
        self._job()._create_native_statement([self._tx('TX-2', amount=-40)])
        self._job()._create_native_statement([self._tx('102', amount=-40)])
        self.assertEqual(len(self._lines()), 2)

    def test_two_equal_payments_same_day_kept(self):
        txs = [self._tx('a1'), self._tx('a2')]
        stmt = self._job()._create_native_statement(txs)
        self.assertEqual(len(stmt.line_ids), 2)
        self.assertEqual(len(set(stmt.line_ids.mapped('l10n_ua_import_fp'))), 2)
        # Повторний імпорт тим самим чи іншим каналом нічого не додає.
        self.assertFalse(self._job()._create_native_statement(txs))
        self.assertFalse(self._job()._create_native_statement(
            [self._tx('b1'), self._tx('b2')]))
        self.assertEqual(len(self._lines()), 2)

    def test_only_missing_equal_payment_imported(self):
        """У базі один платіж, у джерелі два однакові — додається один."""
        self._job()._create_native_statement([self._tx('a1')])
        stmt = self._job()._create_native_statement(
            [self._tx('x1'), self._tx('x2')])
        self.assertEqual(len(stmt.line_ids), 1)
        self.assertEqual(len(self._lines()), 2)

    def test_partial_day_skip_reported(self):
        """Дозавантаження частини дня (сценарій QA partial_day, П17.1).

        У базі платіж A; нове джерело містить лише другий такий самий
        платіж з іншим id. Він не імпортується, але потрапляє в результат
        задачі: лічильник і запис журналу без IBAN.
        """
        first = self._job()
        first._create_native_statement([self._tx('a1')])
        self.assertEqual(first.skipped_fp_count, 0)
        job = self._job()
        stmt = job._create_native_statement([self._tx('a4')])
        self.assertFalse(stmt)
        self.assertEqual(len(self._lines()), 1)
        self.assertEqual(job.skipped_fp_count, 1)
        logs = job.log_ids.filtered(lambda l: l.level == 'warning')
        self.assertEqual(len(logs), 1)
        self.assertIn('a4', logs.message)
        self.assertIn('01.09.2026', logs.message)
        self.assertIn('2500.50', logs.message)
        self.assertNotIn(CLIENT_IBAN, logs.message + (logs.data or ''))
        # Збіг за uid (той самий рух повторно) — не «можливий дубль».
        again = self._job()
        again._create_native_statement([self._tx('a1')])
        self.assertEqual(again.skipped_fp_count, 0)
        self.assertFalse(again.log_ids.filtered(
            lambda l: l.level == 'warning'))

    def test_fp_ignores_iban_spaces_and_case(self):
        self._job()._create_native_statement([self._tx('1')])
        spaced = ' '.join(CLIENT_IBAN[i:i + 4] for i in range(0, 29, 4)).lower()
        self.assertFalse(self._job()._create_native_statement(
            [self._tx('2', iban=spaced)]))

    def test_different_day_or_amount_not_merged(self):
        self._job()._create_native_statement([self._tx('1')])
        self._job()._create_native_statement([self._tx('2', date='2026-09-02')])
        self._job()._create_native_statement([self._tx('3', amount=2500.51)])
        self.assertEqual(len(self._lines()), 3)

    def test_fp_formula(self):
        stmt = self._job()._create_native_statement([self._tx('1')])
        base = '%s|2026-09-01|2500.50|%s|1' % (self.journal.id, CLIENT_IBAN)
        self.assertEqual(stmt.line_ids.l10n_ua_import_fp,
                         hashlib.md5(base.encode()).hexdigest())

    def test_post_migrate_fills_same_fp(self):
        """post-migrate 20.0.1.3.0 дає ті самі ключі, що й імпорт."""
        stmt = self._job()._create_native_statement([
            self._tx('a1'), self._tx('a2'),
            self._tx('a3', amount=-40, iban=''),
            self._tx('a4', date='2026-09-03')])
        lines = stmt.line_ids
        expected = {line.id: line.l10n_ua_import_fp for line in lines}
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE account_bank_statement_line SET l10n_ua_import_fp = NULL "
            "WHERE id IN %s", [tuple(lines.ids)])
        module = _load_post_migrate()
        module.migrate(self.env.cr, '20.0.1.2.0')
        lines.invalidate_recordset(['l10n_ua_import_fp'])
        self.assertEqual({line.id: line.l10n_ua_import_fp for line in lines},
                         expected)
        # Ідемпотентно: повторний запуск нічого не змінює.
        self.assertEqual(module.fill_import_fp(self.env.cr), 0)
