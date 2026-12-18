"""Формат файлу для профілів 4 банків з даних l10n_ua_bank_sync (ADR 0017, П19, #788)."""

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

XMLIDS = (
    'bank_profile_ukrsib',
    'bank_profile_sense',
    'bank_profile_creditagricole',
    'bank_profile_abank',
)


@tagged('post_install', '-at_install')
class TestBankProfileTextData(TransactionCase):

    def test_formats_unconfirmed(self):
        for xmlid in XMLIDS:
            with self.subTest(xmlid=xmlid):
                profile = self.env.ref(f'l10n_ua_bank_sync.{xmlid}')
                self.assertFalse(profile.text_format_confirmed)
                self.assertTrue(profile.text_format_missing)

    def test_ukrsib_columns_from_manual(self):
        profile = self.env.ref('l10n_ua_bank_sync.bank_profile_ukrsib')
        self.assertEqual(profile.text_delimiter, 'semicolon')
        self.assertEqual(
            (profile.text_col_date, profile.text_col_debit,
             profile.text_col_credit, profile.text_col_purpose),
            (4, 13, 14, 15))

    def test_unconfirmed_format_stops_import(self):
        for i, xmlid in enumerate(XMLIDS):
            with self.subTest(xmlid=xmlid):
                profile = self.env.ref(f'l10n_ua_bank_sync.{xmlid}')
                journal = self.env['account.journal'].create(
                    {'name': profile.name, 'type': 'bank', 'code': f'TPD{i}'})
                config = self.env['l10n_ua.bank.sync.config'].create({
                    'name': profile.name, 'provider': 'text', 'journal_id': journal.id,
                    'bank_profile_id': profile.id, 'channel': 'file'})
                with self.assertRaisesRegex(UserError, 'ще не підтверджено'):
                    config._parse_transactions(
                        config._file_to_payload('01.12.2026;1;2'.encode('utf-8')))
