"""Bonus lines of the payslip: the accrual type of the bonus type, the link to
the bonus, one line per bonus over recomputations."""

from datetime import date

from odoo.tests import tagged

from odoo.addons.l10n_ua_hr_salary.tests.common import SalaryTestCase


@tagged('post_install', '-at_install')
class TestBonusPayslip(SalaryTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.employee.bonus_system_enabled = True
        cls.accrual_bonus = cls.env.ref('l10n_ua_hr_salary.accrual_type_bonus')
        cls.bonus_type = cls.env['hr.bonus.type'].search([
            ('company_id', '=', cls.company.id), ('code', '=', 'PERFORMANCE'),
        ])

    def _payslip(self):
        return self.env['hr.payslip'].create({
            'employee_id': self.employee.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.company.id,
        })

    def _bonus(self, amount=3000.0, bonus_type=None):
        bonus = self.env['hr.bonus'].create({
            'employee_id': self.employee.id,
            'bonus_type_id': (bonus_type or self.bonus_type).id,
            'date': date(2025, 6, 15),
            'amount': amount,
            'company_id': self.company.id,
        })
        bonus.action_confirm()
        return bonus

    def _lines(self, payslip, bonus):
        return payslip.accrual_ids.filtered(lambda line: line.source_ref == bonus)

    def test_new_bonus_type_takes_bonus_accrual_type(self):
        bonus_type = self.env['hr.bonus.type'].create({'name': 'New', 'code': 'NEW_TEST'})
        self.assertEqual(bonus_type.accrual_type_id, self.accrual_bonus)

    def test_line_takes_the_accrual_type_of_the_bonus_type(self):
        """The line takes the accrual type of the bonus type, and with it the
        taxes; it refers to the bonus it pays."""
        no_military = self.accrual_bonus.copy({'code': 'BONUS_NO_MT_TEST', 'is_military_tax': False})
        self.bonus_type.accrual_type_id = no_military
        self.assertFalse(self.bonus_type.is_military_tax)
        bonus = self._bonus()
        payslip = self._payslip()
        payslip.action_compute_sheet()
        line = self._lines(payslip, bonus)
        self.assertEqual(len(line), 1)
        self.assertEqual(line.accrual_type_id, no_military)
        self.assertFalse(line.is_military_tax)
        self.assertEqual(line.amount, 3000.0)
        self.assertTrue(line.is_auto_generated)
        self.assertEqual(bonus.payslip_id, payslip)

    def test_recomputation_keeps_one_line(self):
        bonus = self._bonus()
        payslip = self._payslip()
        payslip.action_compute_sheet()
        payslip.action_compute_sheet()
        self.assertEqual(len(self._lines(payslip, bonus)), 1)
        self.assertEqual(bonus.payslip_id, payslip)

    def test_bonus_of_another_payslip_is_not_added(self):
        bonus = self._bonus()
        first = self._payslip()
        first.action_compute_sheet()
        second = self._payslip()
        second.action_compute_sheet()
        self.assertFalse(self._lines(second, bonus))
        self.assertEqual(len(self._lines(first, bonus)), 1)

    def test_manual_line_made_before_is_not_doubled(self):
        """A bonus line made before the update is manual and refers to no
        bonus: the computation keeps it and adds no line of its own."""
        bonus = self._bonus()
        payslip = self._payslip()
        manual = self.env['hr.payslip.accrual'].create({
            'payslip_id': payslip.id,
            'accrual_type_id': self.accrual_bonus.id,
            'quantity': 1,
            'rate': bonus.amount,
            'amount': bonus.amount,
            'notes': '%s: %s' % (bonus.bonus_type_id.name, bonus.name),
        })
        bonus.payslip_id = payslip
        payslip.action_compute_sheet()
        self.assertTrue(manual.exists())
        self.assertFalse(self._lines(payslip, bonus))
        bonus_lines = payslip.accrual_ids.filtered(lambda line: line.accrual_type_id == self.accrual_bonus)
        self.assertEqual(bonus_lines, manual)
