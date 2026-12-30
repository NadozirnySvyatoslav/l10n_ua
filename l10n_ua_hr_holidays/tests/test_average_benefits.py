"""The averages read the benefits a payslip now accrues as they should.

A payslip pays the days of a sickness or a maternity leave by their own
lines. The sick-leave average leaves those lines out with their days; the
vacation average keeps the sickness benefits and their days, and leaves out
the maternity benefit with its days. A payslip without such lines — every
month closed before they existed — is read as before.
"""
from datetime import date

from dateutil.relativedelta import relativedelta

from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestAverageBenefits(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.currency_id = cls.env.ref('base.UAH')
        cls.employee = cls.env['hr.employee'].create({
            'name': 'Average Benefits Employee',
            'company_id': cls.company.id,
        })
        LeaveType = cls.env['hr.work.entry.type']
        common = {'is_calendar_days': True, 'requires_allocation': False}
        cls.vacation_type = LeaveType.create(dict(
            common, code='T823_ADD', name='Additional Leave (benefits test)',
            ua_leave_category='annual_additional', is_paid=True))
        cls.sick_type = LeaveType.create(dict(
            common, code='T823_SICK', name='Sick Leave (benefits test)',
            ua_leave_category='sick', is_paid=True))

    def setUp(self):
        super().setUp()
        if 'hr.payslip' not in self.env:
            self.skipTest('l10n_ua_hr_salary is not installed')

    def _payslip(self, month, lines):
        """A closed payslip of the month with [(code, amount, days)]."""
        slip = self.env['hr.payslip'].create({
            'employee_id': self.employee.id,
            'company_id': self.company.id,
            'date_from': month,
            'date_to': month + relativedelta(months=1, days=-1),
        })
        for code, amount, days in lines:
            kind = self.env['hr.accrual.type'].search([('code', '=', code)], limit=1)
            self.env['hr.payslip.accrual'].create({
                'payslip_id': slip.id, 'accrual_type_id': kind.id,
                'quantity': days, 'rate': amount / days if days else amount,
                'amount': amount,
            })
        slip.state = 'done'
        return slip

    # Sick leave

    def _sick_average(self):
        sick = self.env['hr.sick.leave'].create({
            'employee_id': self.employee.id,
            'date_from': date(2026, 6, 15),
            'date_to': date(2026, 6, 20),
        })
        return sick._calculate_average_salary()

    def test_sick_average_leaves_out_earlier_benefits_with_their_days(self):
        # March: 31 days, 7 of them on a sickness paid by its benefits.
        # February, closed before benefits were accrued: read as before.
        self._payslip(date(2026, 3, 1), [
            ('SALARY', 24000, 1), ('SICK_EMP', 5000, 5), ('SICK_FSS', 2000, 2)])
        self._payslip(date(2026, 2, 1), [('SALARY', 28000, 1)])
        self.assertAlmostEqual(self._sick_average(),
                               round((24000 + 28000) / (24 + 28), 2), places=2)

    def test_sick_average_leaves_out_a_maternity_benefit_with_its_days(self):
        self._payslip(date(2026, 3, 1), [
            ('SALARY', 11000, 1), ('MATERNITY', 20000, 20)])
        self.assertAlmostEqual(self._sick_average(), 1000.0, places=2)

    def test_sick_average_takes_the_contribution_base(self):
        # Порядок № 1266, п. 3: the material aid and the severance pay are
        # outside the contribution base and stay out; the compensation for
        # unused vacation and the bonus are in it and count.
        self._payslip(date(2026, 3, 1), [
            ('SALARY', 20000, 1), ('BONUS', 4800, 1),
            ('COMP_VAC', 6200, 1), ('MAT_AID', 5000, 1), ('SEVERANCE', 9000, 1)])
        self.assertAlmostEqual(self._sick_average(),
                               round(31000 / 31, 2), places=2)

    # Vacation

    def _vacation(self):
        return self.env['hr.leave'].create({
            'name': 'Vacation',
            'employee_id': self.employee.id,
            'work_entry_type_id': self.vacation_type.id,
            'request_date_from': date(2026, 6, 15),
            'request_date_to': date(2026, 6, 21),
        })

    def _vacation_days(self, leave):
        """Days of March, the only month with a payslip, less its public
        holidays."""
        return 31 - len(self.env['hr.leave']._l10n_ua_period_holidays(self.company, 
            date(2026, 3, 1), date(2026, 3, 31)))

    def test_vacation_average_keeps_sickness_benefits_and_their_days(self):
        # The sickness of March is a validated time off; its days stay in the
        # divisor, since its benefit is in the earnings.
        sick = self.env['hr.leave'].create({
            'name': 'Sickness',
            'employee_id': self.employee.id,
            'work_entry_type_id': self.sick_type.id,
            'request_date_from': date(2026, 3, 9),
            'request_date_to': date(2026, 3, 15),
        })
        sick._action_validate()
        self._payslip(date(2026, 3, 1), [
            ('SALARY', 20000, 1), ('SICK_EMP', 2500, 5), ('SICK_FSS', 1000, 2)])
        leave = self._vacation()
        self.assertAlmostEqual(
            leave._calculate_average_salary(),
            round(23500 / self._vacation_days(leave), 2), places=2)

    def test_vacation_average_leaves_out_a_maternity_benefit_with_its_days(self):
        self._payslip(date(2026, 3, 1), [
            ('SALARY', 20000, 1), ('MATERNITY', 9000, 10)])
        leave = self._vacation()
        self.assertAlmostEqual(
            leave._calculate_average_salary(),
            round(20000 / (self._vacation_days(leave) - 10), 2), places=2)

    def test_vacation_average_takes_basic_salary_only(self):
        # Порядок № 100: the bonus and the extra pay count (п. 3); the
        # compensation for unused vacation, the material aid, the severance
        # pay and the income in kind do not (п. 4).
        self._payslip(date(2026, 3, 1), [
            ('SALARY', 20000, 1), ('BONUS', 3000, 1), ('NIGHT', 700, 1),
            ('SENIORITY', 2000, 1), ('COMP_VAC', 6000, 1),
            ('MAT_AID', 5000, 1), ('SEVERANCE', 9000, 1), ('INKIND', 400, 1)])
        leave = self._vacation()
        self.assertAlmostEqual(
            leave._calculate_average_salary(),
            round(25700 / self._vacation_days(leave), 2), places=2)

    def test_vacation_average_keeps_earlier_vacation_pay(self):
        # The pay of an earlier vacation counts for the next one (п. 3, the
        # last paragraph), though its type is not marked basic salary.
        self._payslip(date(2026, 3, 1), [
            ('SALARY', 15000, 1), ('VACATION', 5000, 7)])
        leave = self._vacation()
        self.assertAlmostEqual(
            leave._calculate_average_salary(),
            round(20000 / self._vacation_days(leave), 2), places=2)

    def test_vacation_average_leaves_out_a_type_not_marked(self):
        kind = self.env['hr.accrual.type'].create({
            'name': 'Разова винагорода', 'code': 'TEST290_ONEOFF',
            'category': 'other', 'is_basic_salary': False,
        })
        self.assertTrue(kind)
        self._payslip(date(2026, 3, 1), [
            ('SALARY', 20000, 1), ('TEST290_ONEOFF', 3000, 1)])
        leave = self._vacation()
        self.assertAlmostEqual(
            leave._calculate_average_salary(),
            round(20000 / self._vacation_days(leave), 2), places=2)

    # The days the earnings are divided by (#823)

    def _days(self, date_from, date_to):
        """Calendar days of the range less its public holidays."""
        return (date_to - date_from).days + 1 - len(
            self.env['hr.leave']._l10n_ua_period_holidays(self.company, date_from, date_to))

    def test_vacation_average_of_the_months_worked(self):
        # Three months at 20 000 and a material aid: the aid is out, and the
        # rest is divided by the days of those months, not of the year.
        self._payslip(date(2026, 3, 1), [('SALARY', 20000, 1)])
        self._payslip(date(2026, 4, 1), [('SALARY', 20000, 1), ('MAT_AID', 5000, 1)])
        self._payslip(date(2026, 5, 1), [('SALARY', 20000, 1)])
        self.assertAlmostEqual(
            self._vacation()._calculate_average_salary(),
            round(60000 / self._days(date(2026, 3, 1), date(2026, 5, 31)), 2), places=2)

    def test_vacation_average_takes_whole_months(self):
        # A vacation from 15 June counts June 2025 – May 2026: the first month
        # whole, and the month of the vacation not at all.
        self._payslip(date(2025, 6, 1), [('SALARY', 12000, 1)])
        self._payslip(date(2026, 5, 1), [('SALARY', 20000, 1)])
        self._payslip(date(2026, 6, 1), [('SALARY', 90000, 1)])
        days = self._days(date(2025, 6, 1), date(2025, 6, 30)) \
            + self._days(date(2026, 5, 1), date(2026, 5, 31))
        self.assertAlmostEqual(self._vacation()._calculate_average_salary(),
                               round(32000 / days, 2), places=2)

    def test_vacation_average_from_the_day_of_the_hire(self):
        self.employee.version_ids[:1].write({
            'date_version': date(2026, 3, 16), 'contract_date_start': date(2026, 3, 16)})
        self._payslip(date(2026, 3, 1), [('SALARY', 8000, 1)])
        self.assertAlmostEqual(
            self._vacation()._calculate_average_salary(),
            round(8000 / self._days(date(2026, 3, 16), date(2026, 3, 31)), 2), places=2)

    def _unpaid(self, date_from, date_to):
        kind = self.env['hr.work.entry.type'].create({
            'code': 'T823_UNPAID', 'name': 'Unpaid Leave (benefits test)', 'ua_leave_category': 'unpaid',
            'is_calendar_days': True, 'requires_allocation': False,
            'is_paid': False})
        leave = self.env['hr.leave'].create({
            'name': 'Unpaid', 'employee_id': self.employee.id,
            'work_entry_type_id': kind.id,
            'request_date_from': date_from, 'request_date_to': date_to})
        leave._action_validate()

    def test_vacation_average_leaves_out_unpaid_days_once(self):
        # Unpaid from 22 March to 30 April, April without a payslip: only the
        # days of March come off.
        self._unpaid(date(2026, 3, 22), date(2026, 4, 30))
        self._payslip(date(2026, 3, 1), [('SALARY', 21000, 1)])
        self.assertAlmostEqual(
            self._vacation()._calculate_average_salary(),
            round(21000 / self._days(date(2026, 3, 1), date(2026, 3, 21)), 2), places=2)
