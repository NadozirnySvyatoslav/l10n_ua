"""Bonus types of each company: created from the standard templates, then
managed by each company on its own."""

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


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

    def test_installation_gave_the_company_the_standard_types(self):
        codes = set(self.Types.search([('company_id', '=', self.env.ref('base.main_company').id)]).mapped('code'))
        self.assertLessEqual(set(self.templates.mapped('code')), codes)

    def test_new_company_gets_the_standard_types(self):
        self.assertEqual(len(self.templates), 6)
        self.assertEqual(set(self.Types.search([('company_id', '=', self.company_a.id)]).mapped('code')),
                         set(self.templates.mapped('code')))
        performance = self._type(self.company_a, 'PERFORMANCE')
        template = self.env.ref('l10n_ua_hr_salary_bonus.bonus_type_template_performance')
        self.assertEqual(performance.name, template.name)
        self.assertEqual(performance.accrual_type_id, template.accrual_type_id)
        self.assertEqual(performance.accrual_type_id, self.env.ref('l10n_ua_hr_salary.accrual_type_bonus'))

    def test_companies_change_their_types_independently(self):
        self._type(self.company_a, 'QUARTERLY').sequence = 99
        self.assertEqual(self._type(self.company_b, 'QUARTERLY').sequence, 30)

    def test_seeding_keeps_what_the_company_did(self):
        changed = self._type(self.company_a, 'QUARTERLY')
        changed.sequence = 99
        archived = self._type(self.company_a, 'HOLIDAY')
        archived.active = False
        created = self.env['hr.bonus.type']._seed_company_types(self.company_a)
        self.assertFalse(created)
        self.assertEqual(changed.sequence, 99)
        self.assertEqual(len(self._type(self.company_a, 'HOLIDAY')), 1)

    def test_seeding_adds_only_what_is_missing(self):
        self._type(self.company_a, 'PROJECT').unlink()
        created = self.env['hr.bonus.type']._seed_company_types(self.company_a | self.company_b)
        self.assertEqual(created.mapped('code'), ['PROJECT'])
        self.assertEqual(created.company_id, self.company_a)

    def test_type_belongs_to_a_company(self):
        self.assertTrue(self.env['hr.bonus.type']._fields['company_id'].required)

    def test_bonus_belongs_to_a_company(self):
        """A bonus always has a company: the field is required and the column
        is NOT NULL, so the restriction of the bonuses needs no case for a
        bonus without company."""
        self.assertTrue(self.env['hr.bonus']._fields['company_id'].required)
        self.env.cr.execute("""
            SELECT is_nullable FROM information_schema.columns
             WHERE table_name = 'hr_bonus' AND column_name = 'company_id'
        """)
        self.assertEqual(self.env.cr.fetchone()[0], 'NO')

    def test_bonus_takes_a_type_of_its_company(self):
        employee = self.env['hr.employee'].create({
            'name': 'Bonus Types Employee', 'company_id': self.company_a.id,
        })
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
        outsider = self.env['res.users'].create({
            'name': 'Bonus Types Outsider', 'login': 'bonus_types_outsider',
            'group_ids': [(6, 0, [self.env.ref('hr.group_hr_user').id])],
            'company_id': self.company_a.id,
            'company_ids': [(6, 0, self.company_a.ids)],
        })
        with self.assertRaises(AccessError):
            self._type(self.company_b, 'PERFORMANCE').with_user(outsider).read(['name'])

    def test_hr_user_reads_the_templates(self):
        user = self.env['res.users'].create({
            'name': 'Bonus Templates Reader', 'login': 'bonus_templates_reader',
            'group_ids': [(6, 0, [self.env.ref('hr.group_hr_user').id])],
        })
        self.assertTrue(self.env['hr.bonus.type.template'].with_user(user).search([]))
        with self.assertRaises(AccessError):
            self.templates[:1].with_user(user).write({'name': 'Changed'})
