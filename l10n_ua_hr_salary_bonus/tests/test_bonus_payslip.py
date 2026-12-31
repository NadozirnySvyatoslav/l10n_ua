"""Bonuses in the payslip: one auto-generated line per bonus, whatever the
order of the actions, taxed by the bonus type, with the period it is for."""

from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.l10n_ua_hr_salary.tests.common import SalaryTestCase


@tagged('post_install', '-at_install')
class TestBonusPayslip(SalaryTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.employee.bonus_system_enabled = True
        cls.env['hr.bonus.type']._seed_company_types(cls.company)
        Types = cls.env['hr.bonus.type'].with_context(active_test=False)
        cls.performance = Types.search([('company_id', '=', cls.company.id), ('code', '=', 'PERFORMANCE')])
        cls.quarterly = Types.search([('company_id', '=', cls.company.id), ('code', '=', 'QUARTERLY')])
        cls.accrual_bonus = cls.env.ref('l10n_ua_hr_salary.accrual_type_bonus')
        cls.accrual_bonus_quarter = cls.env.ref('l10n_ua_hr_salary.accrual_type_bonus_quarter')

    def _payslip(self):
        return self.env['hr.payslip'].create({
            'employee_id': self.employee.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.company.id,
        })

    def _bonus(self, amount=3000.0, bonus_type=None, **values):
        bonus = self.env['hr.bonus'].create({
            'employee_id': self.employee.id,
            'bonus_type_id': (bonus_type or self.performance).id,
            'date': date(2025, 6, 15),
            'amount': amount,
            'company_id': self.company.id,
            **values,
        })
        bonus.action_confirm()
        return bonus

    def _lines(self, payslip, bonus):
        return payslip.accrual_ids.filtered(lambda line: line.bonus_id == bonus)

    def test_one_line_whatever_the_recomputations(self):
        bonus = self._bonus()
        payslip = self._payslip()
        payslip.action_compute_sheet()
        payslip.action_compute_sheet()
        line = self._lines(payslip, bonus)
        self.assertEqual(len(line), 1)
        self.assertEqual((line.amount, line.accrual_type_id, line.is_auto_generated), (3000.0, self.accrual_bonus, True))
        self.assertEqual(bonus.payslip_id, payslip)

    def test_reset_to_draft_removes_the_line(self):
        bonus = self._bonus()
        payslip = self._payslip()
        payslip.action_compute_sheet()
        bonus.action_draft()
        self.assertFalse(self._lines(payslip, bonus))
        self.assertFalse(bonus.payslip_id)
        # Confirmed again: one line again
        bonus.action_confirm()
        payslip.action_compute_sheet()
        self.assertEqual(len(self._lines(payslip, bonus)), 1)

    def test_cancel_and_delete_remove_the_line(self):
        bonus = self._bonus()
        other = self._bonus(amount=1000.0)
        payslip = self._payslip()
        payslip.action_compute_sheet()
        bonus.action_cancel()
        self.assertFalse(self._lines(payslip, bonus))
        other.unlink()
        self.assertFalse(payslip.accrual_ids.filtered('bonus_id'))

    def test_bonus_in_one_payslip_only(self):
        bonus = self._bonus()
        first = self._payslip()
        first.action_compute_sheet()
        second = self._payslip()
        second.action_compute_sheet()
        self.assertEqual(bonus.payslip_id, first)
        self.assertFalse(self._lines(second, bonus))
        self.assertEqual(len(self._lines(first, bonus)), 1)

    def test_removed_line_comes_back(self):
        bonus = self._bonus()
        payslip = self._payslip()
        payslip.action_compute_sheet()
        self._lines(payslip, bonus).unlink()
        payslip.action_compute_sheet()
        self.assertEqual(len(self._lines(payslip, bonus)), 1)

    def test_bonus_of_a_done_payslip_stays(self):
        bonus = self._bonus()
        payslip = self._payslip()
        payslip.action_compute_sheet()
        payslip.state = 'done'
        with self.assertRaises(UserError):
            bonus.action_draft()
        with self.assertRaises(UserError):
            bonus.unlink()
        self.assertEqual(len(self._lines(payslip, bonus)), 1)

    def test_taxed_by_the_bonus_type(self):
        self.performance.is_military_tax = False
        bonus = self._bonus()
        payslip = self._payslip()
        payslip.action_compute_sheet()
        line = self._lines(payslip, bonus)
        self.assertTrue(self.accrual_bonus.is_military_tax)
        self.assertFalse(line.is_military_tax)
        self.assertTrue(line.is_taxable_pdfo)
        self.assertEqual(payslip.military_tax_base, payslip.gross_salary - bonus.amount)

    def test_period_of_a_quarterly_bonus(self):
        bonus = self._bonus(bonus_type=self.quarterly, period_to=date(2025, 3, 31))
        self.assertEqual(bonus.accrual_type_id, self.accrual_bonus_quarter)
        payslip = self._payslip()
        payslip.action_compute_sheet()
        line = self._lines(payslip, bonus)
        self.assertEqual((line.accrual_type_id, line.l10n_ua_bonus_period_to), (self.accrual_bonus_quarter, date(2025, 3, 1)))

    def test_without_accrual_type_the_monthly_bonus(self):
        bonus = self._bonus()
        bonus.action_draft()
        bonus.accrual_type_id = False
        bonus.action_confirm()
        payslip = self._payslip()
        payslip.action_compute_sheet()
        self.assertEqual(self._lines(payslip, bonus).accrual_type_id, self.accrual_bonus)

    def test_period_ending_checks(self):
        with self.assertRaises(ValidationError):
            self._bonus(period_to=date(2025, 3, 31))  # a monthly bonus
        with self.assertRaises(ValidationError):
            self._bonus(bonus_type=self.quarterly, period_to=date(2025, 7, 31))  # after the month of the bonus

    def test_recomputation_copy_includes_the_bonuses(self):
        bonus = self._bonus()
        payslip = self._payslip()
        payslip.action_compute_sheet()
        self.assertEqual(payslip._recompute_period_gross(), payslip.gross_salary)
        self.assertEqual(bonus.payslip_id, payslip)
        self.assertEqual(len(self._lines(payslip, bonus)), 1)
