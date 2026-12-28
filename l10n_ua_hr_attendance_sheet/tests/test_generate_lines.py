"""«Generate Lines» keeps what was entered by hand (#819)."""
from datetime import date

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestGenerateLines(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.department = cls.env['hr.department'].create({
            'name': 'Generate Lines Department', 'company_id': cls.company.id})
        cls.first, cls.second = cls.env['hr.employee'].create([{
            'name': name, 'company_id': cls.company.id,
            'department_id': cls.department.id,
        } for name in ('Generate Lines First', 'Generate Lines Second')])
        # 20.0 generates lines only for employees under a contract
        cls._hire(cls.first | cls.second)
        cls.sheet = cls.env['hr.timesheet'].create({
            'month': '7', 'year': 2025, 'company_id': cls.company.id,
            'department_id': cls.department.id})
        cls.sheet.action_generate_lines()

    @staticmethod
    def _hire(employees):
        for employee in employees:
            employee.version_ids[:1].write({
                'date_version': date(2024, 1, 1),
                'contract_date_start': date(2024, 1, 1)})

    def _line(self, employee):
        return self.sheet.line_ids.filtered(lambda l: l.employee_id == employee)

    def _day(self, employee, day=1):
        return self._line(employee).day_ids.filtered(lambda d: d.date == date(2025, 7, day))

    def test_entered_hours_are_kept(self):
        line = self._line(self.first)
        self._day(self.first).hours = 3.5
        self.sheet.action_generate_lines()
        self.assertEqual(self._line(self.first), line)
        self.assertEqual(self._day(self.first).hours, 3.5)
        self.assertEqual(len(self.sheet.line_ids), 2)

    def test_new_employee_is_added(self):
        self._day(self.first).hours = 3.5
        third = self.env['hr.employee'].create({
            'name': 'Generate Lines Third', 'company_id': self.company.id,
            'department_id': self.department.id})
        self._hire(third)
        self.sheet.action_generate_lines()
        self.assertEqual(len(self._line(third).day_ids), 31)
        self.assertEqual(self._day(self.first).hours, 3.5)

    def test_line_added_by_hand_gets_its_days(self):
        # An employee of another department, so the button would not add them
        guest = self.env['hr.employee'].create({
            'name': 'Generate Lines Guest', 'company_id': self.company.id})
        line = self.env['hr.timesheet.line'].create({
            'timesheet_id': self.sheet.id, 'employee_id': guest.id})
        self.assertFalse(line.day_ids)
        self.sheet.action_generate_lines()
        self.assertTrue(line.exists())
        self.assertEqual(len(line.day_ids), 31)

    def test_single_line_is_filled_alone(self):
        planned = self._day(self.first).hours
        self._day(self.first).hours = planned + 1
        self._day(self.second).hours = planned + 1
        self._line(self.first).action_generate_days()
        self.assertEqual(self._day(self.first).hours, planned)
        self.assertEqual(self._day(self.second).hours, planned + 1)

    def test_regenerate_rebuilds_everything(self):
        planned = self._day(self.first).hours
        self._day(self.first).hours = planned + 1
        self.sheet.action_regenerate_lines()
        self.assertEqual(self._day(self.first).hours, planned)
        self.assertEqual(self.sheet.line_ids.employee_id, self.first | self.second)
