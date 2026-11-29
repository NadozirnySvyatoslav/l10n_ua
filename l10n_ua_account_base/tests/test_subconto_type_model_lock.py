"""Модель використаного виду субконто не змінюється (#729).

Без перевірки зміна моделі виду тихо перенаправляла проведені проводки:
res_model рядка субконто — related від виду, тож res_id журналу ставав
партнером з тим самим id (або ForeignKeyViolation, якщо такого немає).
Після #706 model_name — Selection із закритого переліку, тому в тестах
лише моделі з BASE_SUBCONTO_MODELS.
"""

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSubcontoTypeModelLock(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.type_journal = cls.env['l10n_ua.subconto.type'].create({
            'name': 'QA journal 729', 'code': 'QA_JRN_729',
            'model_name': 'account.journal',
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
            'subconto_type_id': cls.type_journal.id,
            'res_id': cls.journal.id,
        })
        move.action_post()

    def test_used_type_model_change_refused(self):
        """Кроки QA: вид account.journal із проведеним значенням → res.partner."""
        with self.assertRaisesRegex(ValidationError, 'QA journal 729'):
            self.type_journal.write({'model_name': 'res.partner'})
        self.assertEqual(self.type_journal.model_name, 'account.journal')
        value = self.line.subconto_ids.filtered(
            lambda s: s.subconto_type_id == self.type_journal)
        self.assertEqual(value.res_model, 'account.journal')
        self.assertEqual(value.res_id, self.journal.id)
        self.assertEqual(self.line.subconto_partner_id, self.partner)

    def test_used_account_type_refused_without_fk_error(self):
        """Варіант QA: account.account → res.partner.bank — відмова, а не ForeignKeyViolation."""
        type_acc = self.env['l10n_ua.subconto.type'].create({
            'name': 'QA account 729', 'code': 'QA_ACC_729',
            'model_name': 'account.account',
        })
        self.env['l10n_ua.move.line.subconto'].create({
            'move_line_id': self.line.id,
            'subconto_type_id': type_acc.id,
            'res_id': self.acc_b.id,
        })
        with self.assertRaises(ValidationError):
            type_acc.write({'model_name': 'res.partner.bank'})
        self.assertEqual(type_acc.model_name, 'account.account')

    def test_unused_type_model_change_allowed(self):
        type_free = self.env['l10n_ua.subconto.type'].create({
            'name': 'QA free 729', 'code': 'QA_FREE_729',
            'model_name': 'account.journal',
        })
        type_free.write({'model_name': 'res.partner'})
        self.assertEqual(type_free.model_name, 'res.partner')

    def test_used_type_other_fields_and_same_model_allowed(self):
        self.type_journal.write({'name': 'QA journal 729 нова назва',
                               'field_name': 'code',
                               'model_name': 'account.journal'})
        self.assertEqual(self.type_journal.model_name, 'account.journal')

    def test_batch_write_refused_if_any_used(self):
        type_free = self.env['l10n_ua.subconto.type'].create({
            'name': 'QA free2 729', 'code': 'QA_FREE2_729',
            'model_name': 'account.journal',
        })
        with self.assertRaises(ValidationError):
            (self.type_journal | type_free).write({'model_name': 'res.partner'})
        self.assertEqual(type_free.model_name, 'account.journal')
