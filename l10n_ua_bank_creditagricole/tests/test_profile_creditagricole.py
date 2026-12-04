"""Профіль Креді Агріколь Банк: банк за МФО, канал «файл», непідтверджений формат не імпортується (#788)."""

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestProfileCreditagricole(TransactionCase):

    def test_profile(self):
        profile = self.env.ref('l10n_ua_bank_creditagricole.bank_profile_creditagricole')
        self.assertEqual(profile.mfo, '300614')
        self.assertEqual(profile._l10n_ua_channels(), ['file'])
        self.assertFalse(profile.text_format_confirmed)
        self.assertTrue(profile.text_format_missing)

    def test_unconfirmed_format_stops_import(self):
        profile = self.env.ref('l10n_ua_bank_creditagricole.bank_profile_creditagricole')
        journal = self.env['account.journal'].create({'name': 'Креді Агріколь Банк', 'type': 'bank', 'code': 'TP614'})
        config = self.env['l10n_ua.bank.sync.config'].create({
            'name': 'Креді Агріколь Банк', 'provider': 'text', 'journal_id': journal.id,
            'bank_profile_id': profile.id, 'channel': 'file'})
        with self.assertRaisesRegex(UserError, 'ще не підтверджено'):
            config._parse_transactions(config._file_to_payload('01.12.2026;1;2'.encode('utf-8')))
