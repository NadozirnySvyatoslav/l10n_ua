"""#766: токени Приват бачить лише менеджер, синхронізацію запускає бухгалтер."""

from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

MANAGER_GROUP = 'l10n_ua_account_base.group_ua_manager'
TOKEN = 'privat-secret-token'


class _Resp:
    status_code = 200
    text = '{}'

    def json(self):
        return {'balances': []}


@tagged('post_install', '-at_install')
class TestPrivatTokenAccess(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        journal = cls.env['account.journal'].create({
            'name': 'Privat API', 'type': 'bank', 'code': 'PAPI',
            'company_id': cls.env.company.id})
        cls.cfg = cls.env['l10n_ua.bank.sync.config'].create({
            'name': 'Privat API', 'provider': 'privat',
            'journal_id': journal.id,
            'privat_api_token': TOKEN,
            'privat_merchant_password': 'merchant-secret'})
        cls.accountant = new_test_user(
            cls.env, login='privat_acc_766',
            groups='base.group_user,l10n_ua_account_base.group_ua_accountant')

    def test_fields_restricted(self):
        for fname in ('privat_api_token', 'privat_merchant_password'):
            self.assertEqual(self.cfg._fields[fname].groups, MANAGER_GROUP)
        cfg = self.cfg.with_user(self.accountant)
        for fname in ('privat_api_token', 'privat_merchant_password'):
            with self.assertRaises(AccessError):
                cfg.read([fname])

    def test_accountant_uses_token_via_sudo(self):
        cfg = self.cfg.with_user(self.accountant)
        with patch('requests.get', return_value=_Resp()) as get:
            cfg.action_test_connection()
        self.assertEqual(get.call_args.kwargs['headers']['token'], TOKEN)
