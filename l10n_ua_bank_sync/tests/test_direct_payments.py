"""Оплати без виписки: прямо на рахунок банку і перенесення зависших оплат."""

from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestDirectPayments(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.journal = cls.env['account.journal'].create({
            'name': 'UA Bank DP', 'type': 'bank', 'code': 'DPBK'})
        cls.partner = cls.env['res.partner'].create({'name': 'Покупець DP'})
        cls.bank_account = cls.journal.default_account_id

    def _payment(self, payment_type='inbound', amount=100.0):
        payment = self.env['account.payment'].create({
            'journal_id': self.journal.id, 'payment_type': payment_type,
            'partner_type': 'customer' if payment_type == 'inbound' else 'supplier',
            'partner_id': self.partner.id, 'amount': amount, 'date': '2026-12-02'})
        payment.action_post()
        return payment

    def test_toggle_sets_payment_accounts(self):
        self.assertFalse(self.journal.l10n_ua_direct_payments)
        with Form(self.journal) as form:
            form.l10n_ua_direct_payments = True
        lines = self.journal.inbound_payment_method_line_ids | self.journal.outbound_payment_method_line_ids
        self.assertEqual(lines.payment_account_id, self.bank_account)
        self.assertTrue(self.journal.l10n_ua_direct_payments)
        payment = self._payment()
        self.assertIn(self.bank_account, payment.move_id.line_ids.account_id)
        self.assertTrue(payment.is_matched)
        self.journal.l10n_ua_direct_payments = False
        self.assertFalse(lines.payment_account_id)

    def test_move_outstanding_to_bank(self):
        inbound = self._payment('inbound', 250.0)
        outbound = self._payment('outbound', 40.0)
        self.assertFalse(inbound.is_matched)
        self.assertEqual(self.journal.l10n_ua_outstanding_payment_count, 2)
        self.journal.l10n_ua_direct_payments = True
        action = self.journal.action_l10n_ua_move_outstanding_to_bank()
        moves = self.env['account.move'].browse(action['domain'][0][2])
        self.assertEqual(len(moves), 2)
        self.assertTrue(all(m.state == 'posted' for m in moves))
        self.assertEqual(set(moves.mapped('date')), {inbound.date})
        self.assertTrue(inbound.is_matched)
        self.assertTrue(outbound.is_matched)
        bank_lines = moves.line_ids.filtered(lambda l: l.account_id == self.bank_account)
        self.assertEqual(sorted(bank_lines.mapped('balance')), [-40.0, 250.0])
        self.journal.invalidate_recordset(['l10n_ua_outstanding_payment_count'])
        self.assertEqual(self.journal.l10n_ua_outstanding_payment_count, 0)
        with self.assertRaises(UserError):
            self.journal.action_l10n_ua_move_outstanding_to_bank()
