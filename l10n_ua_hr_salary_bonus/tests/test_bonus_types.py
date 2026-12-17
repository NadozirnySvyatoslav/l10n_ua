"""Bonus types of each company: created from the standard templates, then
managed by each company on its own."""

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger


@tagged('post_install', '-at_install')
class TestBonusTypes(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Company = cls.env['res.company']
        cls.company_a = Company.create({'name': 'Bonus Types Company A'})
        cls.company_b = Company.create({'name': 'Bonus Types Company B'})
        cls.templates = cls.env['hr.bonus.type.template'].search([])
        cls.Types = cls.env['hr.bonus.type'].with_context(active_test=False)

    def _type(self, company, code):
        return self.Types.search([('company_id', '=', company.id), ('code', '=', code)])

    def test_new_company_gets_the_standard_types(self):
        self.assertTrue(self.templates)
        self.assertEqual(set(self.Types.search([('company_id', '=', self.company_a.id)]).mapped('code')),
                         set(self.templates.mapped('code')))
        self.assertEqual(self._type(self.company_a, 'QUARTERLY').accrual_type_id,
                         self.env.ref('l10n_ua_hr_salary.accrual_type_bonus_quarter'))
        self.assertEqual(self._type(self.company_a, 'ANNUAL').accrual_type_id,
                         self.env.ref('l10n_ua_hr_salary.accrual_type_bonus_year'))

    def test_companies_change_their_types_independently(self):
        self._type(self.company_a, 'QUARTERLY').is_military_tax = False
        self.assertTrue(self._type(self.company_b, 'QUARTERLY').is_military_tax)

    def test_seeding_keeps_what_the_company_did(self):
        changed = self._type(self.company_a, 'QUARTERLY')
        changed.is_military_tax = False
        archived = self._type(self.company_a, 'HOLIDAY')
        archived.active = False
        created = self.env['hr.bonus.type']._seed_company_types(self.company_a)
        self.assertFalse(created)
        self.assertFalse(changed.is_military_tax)
        self.assertEqual(len(self._type(self.company_a, 'HOLIDAY')), 1)

    def test_type_belongs_to_a_company(self):
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'):
            self.env['hr.bonus.type'].create({'name': 'Shared', 'code': 'SHARED', 'company_id': False})
            self.env.flush_all()

    def test_bonus_takes_a_type_of_its_company(self):
        employee = self.env['hr.employee'].create({'name': 'Bonus Types Employee', 'company_id': self.company_a.id})
        with self.assertRaises(UserError):
            self.env['hr.bonus'].create({
                'employee_id': employee.id, 'company_id': self.company_a.id,
                'bonus_type_id': self._type(self.company_b, 'PERFORMANCE').id, 'amount': 100.0,
            })

    def test_the_companies_of_the_switcher(self):
        user = self.env['res.users'].create({
            'name': 'Bonus Types Officer', 'login': 'bonus_types_officer',
            'group_ids': [(6, 0, [self.env.ref('hr.group_hr_user').id])],
            'company_id': self.company_a.id,
            'company_ids': [(6, 0, (self.company_a | self.company_b).ids)],
        })
        Types = self.env['hr.bonus.type'].with_user(user)
        both = Types.with_context(allowed_company_ids=(self.company_a | self.company_b).ids).search([])
        self.assertEqual(both.company_id, self.company_a | self.company_b)
        only_a = Types.with_context(allowed_company_ids=self.company_a.ids).search([])
        self.assertEqual(only_a.company_id, self.company_a)
        # No access to a company: its types cannot be read
        outsider = self.env['res.users'].create({
            'name': 'Bonus Types Outsider', 'login': 'bonus_types_outsider',
            'group_ids': [(6, 0, [self.env.ref('hr.group_hr_user').id])],
            'company_id': self.company_a.id,
            'company_ids': [(6, 0, self.company_a.ids)],
        })
        with self.assertRaises(AccessError):
            self._type(self.company_b, 'PERFORMANCE').with_user(outsider).read(['name'])
