"""Рядок 1520 «Довгострокові забезпечення»: рахунки 47 з ознакою (#717)."""

from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import AccountingTestCase

D = date(2046, 3, 10)


@tagged('post_install', '-at_install', 'l10n_ua_accounting')
class TestLtProvision(AccountingTestCase):

    _own_company = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.acc_471 = cls._account('471', 'Гарантії понад 12 місяців', 'liability_current')
        cls.acc_472 = cls._account('472', 'Забезпечення відпусток', 'liability_current')
        cls.acc_92 = cls._account('92', 'Адміністративні витрати', 'expense')
        for account, amount in ((cls.acc_471, 120000), (cls.acc_472, 30000)):
            cls._entry(cls.acc_92, account, amount)

    @classmethod
    def _account(cls, code, name, account_type, company=None):
        company = company or cls.company
        Account = cls.env['account.account'].with_company(company)
        return Account.search([
            ('code', '=', code), ('company_ids', 'in', company.id)], limit=1,
        ) or Account.create({
            'code': code, 'name': name, 'account_type': account_type,
            'company_ids': [(6, 0, company.ids)],
        })

    @classmethod
    def _entry(cls, debit_account, credit_account, amount):
        cls.env['account.move'].create({
            'move_type': 'entry', 'journal_id': cls.misc_journal.id, 'date': D,
            'line_ids': [
                (0, 0, {'account_id': debit_account.id, 'debit': amount}),
                (0, 0, {'account_id': credit_account.id, 'credit': amount}),
            ],
        }).action_post()

    def _balance(self):
        report = self.env['l10n_ua.balance.report'].create({
            'date_to': date(2046, 12, 31), 'company_id': self.company.id})
        report.action_compute()
        return report

    def _amounts(self, report):
        return {line.code: line.current_amount for line in report.line_ids if line.code}

    def test_default_keeps_everything_current(self):
        self.assertFalse(self.acc_471.l10n_ua_lt_provision)
        amounts = self._amounts(self._balance())
        self.assertEqual((amounts['1520'], amounts['1660']), (0.0, 150000.0))
        self.assertEqual(amounts['1300'], amounts['1900'])

    def test_marked_account_goes_to_1520(self):
        self.acc_471.l10n_ua_lt_provision = True
        report = self._balance()
        amounts = self._amounts(report)
        self.assertEqual((amounts['1520'], amounts['1660']), (120000.0, 30000.0))
        self.assertEqual((amounts['1595'], amounts['1695']), (120000.0, 30000.0))
        self.assertEqual(amounts['1300'], amounts['1900'])
        form = report._form_values()
        self.assertEqual((form['1520'][1], form['1660'][1]), (120.0, 30.0))

    def test_drill_down_follows_the_mark(self):
        self.acc_471.l10n_ua_lt_provision = True
        report = self._balance()
        for code, account in (('1520', self.acc_471), ('1660', self.acc_472)):
            action = report.line_ids.filtered(
                lambda line, c=code: line.code == c).action_view_move_lines()
            self.assertEqual(
                self.env['account.move.line'].search(action['domain']).account_id, account)

    def test_small_and_micro_forms(self):
        self.acc_471.l10n_ua_lt_provision = True
        for kind in ('small', 'micro'):
            report = self.env['l10n_ua.small.report'].create({
                'kind': kind, 'company_id': self.company.id,
                'date_from': date(2046, 1, 1), 'date_to': date(2046, 12, 31),
            })
            report.action_compute()
            g4 = {line.code: line.amount_g4 for line in report.line_ids if line.part == 'balance'}
            self.assertEqual((g4['1595'], g4['1690']), (120.0, 30.0), kind)
            self.assertEqual(g4['1300'], g4['1900'], kind)

    def test_only_accounts_of_47(self):
        receivable = self._account('361', 'Розрахунки з покупцями', 'asset_receivable')
        self.assertTrue(self.acc_471.l10n_ua_is_provision)
        self.assertFalse(receivable.l10n_ua_is_provision)
        with self.assertRaises(ValidationError):
            receivable.l10n_ua_lt_provision = True
        self.acc_471.l10n_ua_lt_provision = True
        with self.assertRaises(ValidationError):
            self.acc_471.code = '6999'

    def test_other_company_is_not_affected(self):
        other = self.env['res.company'].create({
            'name': 'ТОВ Б', 'country_id': self.env.ref('base.ua').id})
        self.env['account.chart.template'].try_loading(
            'ua_psbo', company=other, install_demo=False)
        self.env.user.company_ids |= other
        theirs = self._account('471', 'Забезпечення Б', 'liability_current', other)
        self.assertNotEqual(theirs, self.acc_471)
        self.acc_471.l10n_ua_lt_provision = True
        self.assertFalse(theirs.l10n_ua_lt_provision)
