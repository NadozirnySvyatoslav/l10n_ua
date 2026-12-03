"""Доступ до ЕДО (#774): лише групи ЕДО, а не всі внутрішні користувачі."""

from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install', 'l10n_ua_edo')
class TestEdoAccess(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.edo = cls.env['l10n_ua.edo.account'].create({
            'name': 'ЕДО (тест)', 'company_id': cls.env.company.id, 'edrpou': '11111116'})
        cls.invoice = cls.init_invoice('out_invoice', products=cls.product_a, post=True)
        cls.doc = cls.env['l10n_ua.edo.document'].create({
            'name': 'Рахунок', 'account_id': cls.edo.id, 'direction': 'out', 'state': 'uploaded',
            'res_model': 'account.move', 'res_id': cls.invoice.id})
        company = cls.env.company
        cls.plain = new_test_user(cls.env, 'edo_plain', groups='base.group_user',
                                  company_id=company.id)
        cls.auditor = new_test_user(cls.env, 'edo_auditor',
                                    groups='base.group_user,account.group_account_readonly',
                                    company_id=company.id)
        cls.biller = new_test_user(cls.env, 'edo_biller',
                                   groups='base.group_user,account.group_account_invoice',
                                   company_id=company.id)

    def test_plain_user_has_no_access(self):
        self.assertFalse(self.plain.has_group('l10n_ua_edo.group_edo_user'))
        for model in ('l10n_ua.edo.document', 'l10n_ua.edo.account',
                      'l10n_ua.edo.category', 'l10n_ua.edo.send.wizard'):
            with self.assertRaises(AccessError, msg=model):
                self.env[model].with_user(self.plain).check_access('read')
        with self.assertRaises(AccessError):
            self.doc.with_user(self.plain).read(['name'])

    def test_invoice_without_edo_group_opens(self):
        """Аудитор бачить рахунок, але не документи ЕДО: статус порожній, без помилки."""
        self.assertFalse(self.auditor.has_group('l10n_ua_edo.group_edo_user'))
        move = self.invoice.with_user(self.auditor)
        self.assertEqual(move.edo_document_count, 0)
        self.assertFalse(move.edo_state)
        move.get_views([(False, 'form')])

    def test_biller_gets_edo_user(self):
        self.assertTrue(self.biller.has_group('l10n_ua_edo.group_edo_user'))
        self.assertFalse(self.biller.has_group('l10n_ua_edo.group_edo_manager'))
        move = self.invoice.with_user(self.biller)
        self.assertEqual(move.edo_document_count, 1)
        self.assertEqual(move.edo_state, 'uploaded')
        with self.assertRaises(AccessError):
            self.env['l10n_ua.edo.account'].with_user(self.biller).create({
                'name': 'Чужий', 'company_id': self.env.company.id})

    def test_admin_is_edo_manager(self):
        self.assertTrue(self.env.ref('base.user_admin').has_group('l10n_ua_edo.group_edo_manager'))
