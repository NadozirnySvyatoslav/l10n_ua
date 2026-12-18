"""Базові профілі 4 банків у даних l10n_ua_bank_sync (ADR 0017, П19, #788)."""

from odoo.tests import TransactionCase, tagged

PROFILES = {
    'bank_profile_ukrsib': '351005',
    'bank_profile_sense': '300346',
    'bank_profile_creditagricole': '300614',
    'bank_profile_abank': '307770',
}


@tagged('post_install', '-at_install')
class TestBankProfileData(TransactionCase):

    def test_profiles(self):
        for xmlid, mfo in PROFILES.items():
            with self.subTest(xmlid=xmlid):
                profile = self.env.ref(f'l10n_ua_bank_sync.{xmlid}')
                self.assertEqual(profile.mfo, mfo)
                self.assertEqual(profile._l10n_ua_channels(), ['file'])

    def test_one_profile_per_bank(self):
        """Профіль знаходиться за банком однозначно — без дублів з даних."""
        Profile = self.env['l10n_ua.bank.profile']
        for xmlid in PROFILES:
            with self.subTest(xmlid=xmlid):
                profile = self.env.ref(f'l10n_ua_bank_sync.{xmlid}')
                self.assertEqual(
                    Profile.search_count([('bank_id', '=', profile.bank_id.id)]), 1)
