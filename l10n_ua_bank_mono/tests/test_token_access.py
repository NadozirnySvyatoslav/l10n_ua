"""#766: токен monobank бачить лише менеджер, синхронізацію запускає бухгалтер."""

from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

MANAGER_GROUP = 'l10n_ua_account_base.group_ua_manager'
TOKEN = 'mono-secret-token'


class _Resp:
    status_code = 200
    text = '{}'

    def json(self):
        return {'name': 'Test', 'accounts': []}


@tagged('post_install', '-at_install')
class TestMonoTokenAccess(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        journal = cls.env['account.journal'].create({
            'name': 'Mono API', 'type': 'bank', 'code': 'MAPI',
            'company_id': cls.env.company.id})
        cls.cfg = cls.env['l10n_ua.bank.sync.config'].create({
            'name': 'Mono API', 'provider': 'mono',
            'journal_id': journal.id,
            'mono_api_token': TOKEN})
        cls.accountant = new_test_user(
            cls.env, login='mono_acc_766',
            groups='base.group_user,l10n_ua_account_base.group_ua_accountant')

    def test_field_restricted(self):
        self.assertEqual(self.cfg._fields['mono_api_token'].groups,
                         MANAGER_GROUP)
        cfg = self.cfg.with_user(self.accountant)
        with self.assertRaises(AccessError):
            cfg.read(['mono_api_token'])
        # Ознака «токен є» доступна бухгалтеру (кнопка «Fetch Accounts»).
        self.assertTrue(cfg.mono_has_token)

    def test_accountant_uses_token_via_sudo(self):
        cfg = self.cfg.with_user(self.accountant)
        with patch('requests.get', return_value=_Resp()) as get:
            cfg.action_test_connection()
        self.assertEqual(get.call_args.kwargs['headers']['X-Token'], TOKEN)

    def test_form_view_loads_for_accountant(self):
        cfg = self.cfg.with_user(self.accountant)
        arch = cfg.get_view(view_type='form')['arch']
        self.assertNotIn('name="mono_api_token"', arch)
        self.assertIn('mono_has_token', arch)
