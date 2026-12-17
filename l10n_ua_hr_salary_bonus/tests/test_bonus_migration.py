"""Migration 19.0.1.1.0: shared bonus types split into the companies, the
bonus lines of the payslips linked to their bonus."""

import importlib.util
import os
from datetime import date

from odoo.modules.module import get_module_path
from odoo.tests import tagged

from odoo.addons.l10n_ua_hr_salary.tests.common import SalaryTestCase


def _migration(name):
    path = os.path.join(get_module_path('l10n_ua_hr_salary_bonus'), 'migrations', '19.0.1.1.0', name)
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged('post_install', '-at_install')
class TestBonusMigration(SalaryTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.employee.bonus_system_enabled = True
        cls.env['hr.bonus.type']._seed_company_types(cls.company)
        cls.bonus_type = cls.env['hr.bonus.type'].search([
            ('company_id', '=', cls.company.id), ('code', '=', 'PERFORMANCE'),
        ])
        cls.accrual_bonus = cls.env.ref('l10n_ua_hr_salary.accrual_type_bonus')

    def _payslip(self):
        return self.env['hr.payslip'].create({
            'employee_id': self.employee.id,
            'date_from': date(2025, 6, 1),
            'date_to': date(2025, 6, 30),
            'company_id': self.company.id,
        })

    def _manual_line(self, payslip, bonus):
        """A bonus line as the module created it before: manual, without link."""
        return self.env['hr.payslip.accrual'].create({
            'payslip_id': payslip.id,
            'accrual_type_id': self.accrual_bonus.id,
            'amount': bonus.amount,
            'rate': bonus.amount,
            'notes': '%s: %s' % (bonus.bonus_type_id.name, bonus.name),
        })

    def test_bonus_lines_linked_to_their_bonus(self):
        bonus = self.env['hr.bonus'].create({
            'employee_id': self.employee.id, 'bonus_type_id': self.bonus_type.id,
            'date': date(2025, 6, 15), 'amount': 3000.0, 'company_id': self.company.id,
        })
        bonus.action_confirm()
        current, stale = self._payslip(), self._payslip()
        line = self._manual_line(current, bonus)
        duplicate = self._manual_line(current, bonus)
        left_behind = self._manual_line(stale, bonus)
        bonus.payslip_id = current
        _migration('post-migration.py')._link_payslip_lines(self.env)
        self.assertEqual((line | duplicate | left_behind).bonus_id, bonus)
        self.assertTrue(all((line | duplicate | left_behind).mapped('is_auto_generated')))
        # The next computations leave one line, in the payslip of the bonus
        current.action_compute_sheet()
        stale.action_compute_sheet()
        self.assertEqual(len(current.accrual_ids.filtered(lambda l: l.bonus_id == bonus)), 1)
        self.assertFalse(stale.accrual_ids.filtered(lambda l: l.bonus_id == bonus))

    def test_bonus_without_its_line_released(self):
        bonus = self.env['hr.bonus'].create({
            'employee_id': self.employee.id, 'bonus_type_id': self.bonus_type.id,
            'date': date(2025, 6, 15), 'amount': 3000.0, 'company_id': self.company.id,
        })
        bonus.action_confirm()
        bonus.payslip_id = self._payslip()
        _migration('post-migration.py')._link_payslip_lines(self.env)
        self.assertFalse(bonus.payslip_id)

    def test_shared_type_split_into_the_companies(self):
        other = self.env['res.company'].create({'name': 'Bonus Migration Company'})
        cr = self.env.cr
        # A type without company, as the module allowed it before
        cr.execute("ALTER TABLE hr_bonus_type ALTER COLUMN company_id DROP NOT NULL")
        self.bonus_type.copy({'code': 'SHARED_TEST'}).flush_recordset()
        cr.execute("UPDATE hr_bonus_type SET company_id = NULL WHERE code = 'SHARED_TEST' RETURNING id")
        shared_id = cr.fetchone()[0]
        bonus = self.env['hr.bonus'].create({
            'employee_id': self.employee.id, 'bonus_type_id': self.bonus_type.id,
            'date': date(2025, 6, 15), 'amount': 100.0, 'company_id': self.company.id,
        })
        bonus.flush_recordset()
        cr.execute("UPDATE hr_bonus SET bonus_type_id = %s WHERE id = %s", (shared_id, bonus.id))
        _migration('pre-migration.py')._split_shared_types(cr)
        self.env.invalidate_all()
        Types = self.env['hr.bonus.type'].with_context(active_test=False)
        copies = Types.search([('code', '=', 'SHARED_TEST')])
        self.assertIn(self.company, copies.company_id)
        self.assertIn(other, copies.company_id)
        self.assertEqual(bonus.bonus_type_id.company_id, self.company)
        self.assertEqual(bonus.bonus_type_id.code, 'SHARED_TEST')
        shared = Types.browse(shared_id)
        self.assertFalse(shared.active)
        self.assertTrue(shared.company_id)
