"""Дія Сіті: мінімальний страховий внесок раз на місяць на особу, ВЗ за
загальною ставкою (ч. 14-1 ст. 8 Закону № 2464-VI, #678).

Червень 2025: мінімальна зарплата 8000, внесок 1760,00.
"""
from datetime import date

from odoo.tests import tagged

from .common import SalaryTestCase


@tagged('post_install', '-at_install')
class TestDiiaCity(SalaryTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.version.diia_city_employee = True

    def _slip(self, amount, start=date(2025, 6, 1), end=date(2025, 6, 30), kind=None):
        slip = self.env['hr.payslip'].create({
            'employee_id': self.employee.id, 'company_id': self.company.id,
            'date_from': start, 'date_to': end,
        })
        self._accrue(slip, amount, kind or self.accrual_wage)
        return slip

    def _accrue(self, slip, amount, kind):
        self.env['hr.payslip.accrual'].create({
            'payslip_id': slip.id, 'accrual_type_id': kind.id,
            'quantity': 1, 'rate': amount, 'amount': amount,
        })

    def _assert_esv(self, slip, amount):
        self.assertAlmostEqual(slip.esv_amount, amount, places=2)

    def test_full_month(self):
        slip = self._slip(50000)
        self.assertTrue(slip.is_diia_city)
        self.assertAlmostEqual(slip.pdfo_amount, 2500.0, places=2)
        self.assertAlmostEqual(slip.military_tax_amount, 2500.0, places=2)
        self.assertAlmostEqual(slip.net_salary, 45000.0, places=2)
        self.assertAlmostEqual(slip.esv_base, 8000.0, places=2)
        self._assert_esv(slip, 1760.0)

    def test_gig_contract(self):
        self.version.write({'diia_city_employee': False, 'contract_type_ua': 'gig'})
        slip = self._slip(60000)
        self.assertAlmostEqual(slip.pdfo_amount, 3000.0, places=2)
        self.assertAlmostEqual(slip.military_tax_amount, 3000.0, places=2)
        self._assert_esv(slip, 1760.0)

    def test_not_reduced_for_a_part_of_a_month(self):
        self._assert_esv(self._slip(3000, end=date(2025, 6, 3)), 1760.0)

    def test_not_reduced_for_a_secondary_job(self):
        self.version.employment_type_ua = 'external'
        self._assert_esv(self._slip(4000), 1760.0)

    def test_not_reduced_for_a_disability(self):
        self.employee.disability_group = '2'
        self._assert_esv(self._slip(40000), 1760.0)

    def test_no_pay_no_contribution(self):
        self._assert_esv(self._slip(0), 0.0)

    def test_sickness_is_charged_on_top(self):
        slip = self._slip(30000)
        self._accrue(slip, 2000, self.env.ref('l10n_ua_hr_salary.accrual_type_sick_employer'))
        self._assert_esv(slip, 1760.0 + 440.0)

    def test_one_contribution_a_month(self):
        first = self._slip(10000, end=date(2025, 6, 10))
        second = self._slip(15000, start=date(2025, 6, 11))
        self._assert_esv(first, 1760.0)
        self._assert_esv(second, 0.0)
        first.action_payslip_cancel()
        self._assert_esv(second, 1760.0)
        first.action_payslip_draft()
        self._assert_esv(first, 1760.0)
        self._assert_esv(second, 0.0)
        first.unlink()
        self._assert_esv(second, 1760.0)

    def test_closed_payslip_keeps_the_contribution(self):
        second = self._slip(15000, start=date(2025, 6, 11))
        second.action_payslip_done()
        first = self._slip(10000, end=date(2025, 6, 10))
        self._assert_esv(second, 1760.0)
        self._assert_esv(first, 0.0)

    def test_closed_together(self):
        """An earlier payslip entered later: one contribution once closed."""
        second = self._slip(15000, start=date(2025, 6, 11))
        first = self._slip(10000, end=date(2025, 6, 10))
        (second | first).action_payslip_done()
        self.assertAlmostEqual(first.esv_amount + second.esv_amount, 1760.0, places=2)

    def test_other_month_has_its_own(self):
        self._assert_esv(self._slip(10000), 1760.0)
        self._assert_esv(self._slip(10000, date(2025, 7, 1), date(2025, 7, 31)), 1760.0)
