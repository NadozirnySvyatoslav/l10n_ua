"""Migration 20.0.1.1.0: bonus types become types of their companies."""

import importlib.util
import os
from datetime import date

from odoo.tests import TransactionCase, tagged


def _migration(name):
    path = os.path.join(os.path.dirname(__file__), '..', 'migrations', '20.0.1.1.0', name)
    spec = importlib.util.spec_from_file_location(name.replace('-', '_').replace('.py', ''), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged('post_install', '-at_install')
class TestBonusMigration(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({'name': 'Bonus Migration Company'})
        cls.other = cls.env['res.company'].create({'name': 'Bonus Migration Other Company'})
        cls.employee = cls.env['hr.employee'].create({
            'name': 'Bonus Migration Employee', 'company_id': cls.company.id,
            'bonus_system_enabled': True,
        })
        cls.Types = cls.env['hr.bonus.type'].with_context(active_test=False)
        cls.performance = cls.Types.search([('company_id', '=', cls.company.id), ('code', '=', 'PERFORMANCE')])

    def _bonus(self, amount=100.0):
        bonus = self.env['hr.bonus'].create({
            'employee_id': self.employee.id, 'bonus_type_id': self.performance.id,
            'date': date(2025, 6, 15), 'amount': amount, 'company_id': self.company.id,
        })
        bonus.flush_recordset()
        return bonus

    def _point(self, bonus, type_id):
        """Point a bonus to a type the ORM would refuse, as old data may."""
        self.env.cr.execute("UPDATE hr_bonus SET bonus_type_id = %s WHERE id = %s", (type_id, bonus.id))
        self.env.invalidate_all()

    def test_shared_type_split_into_the_companies(self):
        cr = self.env.cr
        # A type without company, as the module allowed it before
        cr.execute("ALTER TABLE hr_bonus_type ALTER COLUMN company_id DROP NOT NULL")
        self.performance.copy({'code': 'SHARED_TEST'}).flush_recordset()
        cr.execute("UPDATE hr_bonus_type SET company_id = NULL WHERE code = 'SHARED_TEST' RETURNING id")
        shared_id = cr.fetchone()[0]
        bonus = self._bonus(amount=250.0)
        self._point(bonus, shared_id)
        _migration('pre-migration.py')._split_shared_types(cr)
        self.env.invalidate_all()
        copies = self.Types.search([('code', '=', 'SHARED_TEST')])
        self.assertIn(self.company, copies.company_id)
        self.assertIn(self.other, copies.company_id)
        self.assertEqual(bonus.bonus_type_id.company_id, self.company)
        self.assertEqual(bonus.bonus_type_id.code, 'SHARED_TEST')
        self.assertEqual(bonus.amount, 250.0)
        shared = self.Types.browse(shared_id)
        self.assertFalse(shared.active)
        self.assertTrue(shared.company_id)
        cr.execute("SELECT count(*) FROM hr_bonus_type WHERE company_id IS NULL")
        self.assertEqual(cr.fetchone()[0], 0)

    def test_standard_types_lose_their_xmlid(self):
        cr = self.env.cr
        cr.execute("""
            INSERT INTO ir_model_data (module, name, model, res_id, noupdate)
            VALUES ('l10n_ua_hr_salary_bonus', 'bonus_type_performance', 'hr.bonus.type', %s, TRUE)
        """, (self.performance.id,))
        _migration('pre-migration.py').migrate(cr, '20.0.1.0.0')
        cr.execute("""
            SELECT count(*) FROM ir_model_data
             WHERE module = 'l10n_ua_hr_salary_bonus' AND model = 'hr.bonus.type'
        """)
        self.assertEqual(cr.fetchone()[0], 0)
        self.assertTrue(self.performance.exists())

    def test_bonus_moved_to_the_type_of_its_company(self):
        """A bonus of a company pointing to a type of another company takes
        the type of its company with the same code."""
        foreign = self.Types.search([('company_id', '=', self.other.id), ('code', '=', 'PERFORMANCE')])
        bonus = self._bonus(amount=300.0)
        self._point(bonus, foreign.id)
        _migration('post-migration.py')._repoint_bonuses(self.env)
        self.assertEqual(bonus.bonus_type_id, self.performance)
        self.assertEqual(bonus.amount, 300.0)

    def test_custom_foreign_type_copied_into_the_company(self):
        """A type of another company the company has no code for is copied
        into the company."""
        no_esv = self.env.ref('l10n_ua_hr_salary.accrual_type_bonus').copy({'code': 'BONUS_NO_ESV_TEST',
                                                                          'is_esv_base': False})
        custom = self.Types.create({'name': 'Custom', 'code': 'CUSTOM_TEST', 'company_id': self.other.id,
                                    'accrual_type_id': no_esv.id})
        bonus = self._bonus()
        self._point(bonus, custom.id)
        _migration('post-migration.py')._repoint_bonuses(self.env)
        self.assertEqual(bonus.bonus_type_id.company_id, self.company)
        self.assertEqual(bonus.bonus_type_id.code, 'CUSTOM_TEST')
        self.assertEqual(bonus.bonus_type_id.accrual_type_id, no_esv)
        self.assertEqual(custom.company_id, self.other)

    def test_post_migration_seeds_and_narrows_the_rules(self):
        """The restrictions of the bonus types and of the bonuses, both under
        noupdate, keep the records of the companies of the switcher only."""
        rules = (self.env.ref('l10n_ua_hr_salary_bonus.hr_bonus_type_company_rule')
                 | self.env.ref('l10n_ua_hr_salary_bonus.hr_bonus_company_rule'))
        rules.domain = "['|', ('company_id', '=', False), ('company_id', 'in', company_ids)]"
        self.Types.search([('company_id', '=', self.company.id), ('code', '=', 'OTHER')]).unlink()
        _migration('post-migration.py').migrate(self.env.cr, '20.0.1.0.0')
        for rule in rules:
            self.assertEqual(rule.domain, "[('company_id', 'in', company_ids)]")
        self.assertTrue(self.Types.search([('company_id', '=', self.company.id), ('code', '=', 'OTHER')]))
