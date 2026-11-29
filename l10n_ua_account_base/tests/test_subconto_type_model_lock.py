"""Модель використаного виду субконто не змінюється (#729).

Без перевірки зміна моделі виду тихо перенаправляла проведені проводки:
res_model рядка субконто — related від виду, тож res_id=1 з res.users
ставав партнером id=1, а subconto_partner_id проводки — іншим партнером
(або ForeignKeyViolation, якщо такого партнера немає).
"""

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSubcontoTypeModelLock(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        IrModel = cls.env['ir.model']
        cls.m_users = IrModel._get('res.users')
        cls.m_partner = IrModel._get('res.partner')
        cls.m_currency = IrModel._get('res.currency')
        cls.type_users = cls.env['l10n_ua.subconto.type'].create({
            'name': 'QA users 729', 'code': 'QA_USERS_729',
            'model_id': cls.m_users.id,
        })
        cls.partner = cls.env['res.partner'].create({'name': 'Субконто 729'})
        cls.journal = cls.env['account.journal'].create({
            'name': '729 тест', 'code': 'T729', 'type': 'general',
            'company_id': cls.env.company.id})
        cls.acc_a = cls.env['account.account'].create({
            'name': '729 актив', 'code': 'T729A',
            'account_type': 'asset_current',
            'company_ids': [(4, cls.env.company.id)]})
        cls.acc_b = cls.env['account.account'].create({
            'name': '729 дохід', 'code': 'T729B', 'account_type': 'income',
            'company_ids': [(4, cls.env.company.id)]})

        move = cls.env['account.move'].create({
            'move_type': 'entry',
            'journal_id': cls.journal.id,
            'line_ids': [
                (0, 0, {'account_id': cls.acc_a.id, 'debit': 10.0, 'credit': 0.0}),
                (0, 0, {'account_id': cls.acc_b.id, 'debit': 0.0, 'credit': 10.0}),
            ],
        })
        cls.line = move.line_ids.filtered(lambda l: l.account_id == cls.acc_a)
        cls.line.subconto_partner_id = cls.partner
        cls.env['l10n_ua.move.line.subconto'].create({
            'move_line_id': cls.line.id,
            'subconto_type_id': cls.type_users.id,
            'res_id': cls.env.user.id,
        })
        move.action_post()

    def test_used_type_model_change_refused(self):
        """Кроки QA: вид res.users із проведеним значенням → res.partner."""
        with self.assertRaisesRegex(ValidationError, 'QA users 729'):
            self.type_users.write({'model_id': self.m_partner.id})
        self.assertEqual(self.type_users.model_name, 'res.users')
        value = self.line.subconto_ids.filtered(
            lambda s: s.subconto_type_id == self.type_users)
        self.assertEqual(value.res_model, 'res.users')
        self.assertEqual(value.res_id, self.env.user.id)
        self.assertEqual(self.line.subconto_partner_id, self.partner)

    def test_used_currency_type_refused_without_fk_error(self):
        """Варіант QA: res.currency → res.partner — відмова, а не ForeignKeyViolation."""
        type_cur = self.env['l10n_ua.subconto.type'].create({
            'name': 'QA currency 729', 'code': 'QA_CUR_729',
            'model_id': self.m_currency.id,
        })
        self.env['l10n_ua.move.line.subconto'].create({
            'move_line_id': self.line.id,
            'subconto_type_id': type_cur.id,
            'res_id': self.env.ref('base.UAH').id,
        })
        with self.assertRaises(ValidationError):
            type_cur.write({'model_id': self.m_partner.id})
        self.assertEqual(type_cur.model_name, 'res.currency')

    def test_unused_type_model_change_allowed(self):
        type_free = self.env['l10n_ua.subconto.type'].create({
            'name': 'QA free 729', 'code': 'QA_FREE_729',
            'model_id': self.m_users.id,
        })
        type_free.write({'model_id': self.m_partner.id})
        self.assertEqual(type_free.model_name, 'res.partner')

    def test_used_type_other_fields_and_same_model_allowed(self):
        self.type_users.write({'name': 'QA users 729 нова назва',
                               'field_name': 'login',
                               'model_id': self.m_users.id})
        self.assertEqual(self.type_users.model_name, 'res.users')

    def test_batch_write_refused_if_any_used(self):
        type_free = self.env['l10n_ua.subconto.type'].create({
            'name': 'QA free2 729', 'code': 'QA_FREE2_729',
            'model_id': self.m_users.id,
        })
        with self.assertRaises(ValidationError):
            (self.type_users | type_free).write({'model_id': self.m_partner.id})
        self.assertEqual(type_free.model_name, 'res.users')
