"""Migration 20.0.1.2.0: the tax settings of the bonus types move to their
accrual types."""

import importlib.util
import os

from odoo.tests import TransactionCase, tagged


def _migration():
    path = os.path.join(os.path.dirname(__file__), '..', 'migrations', '20.0.1.2.0', 'post-migration.py')
    spec = importlib.util.spec_from_file_location('bonus_accrual_post_migration', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged('post_install', '-at_install')
class TestBonusAccrualMigration(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({'name': 'Bonus Accrual Migration Company'})
        cls.accrual_bonus = cls.env.ref('l10n_ua_hr_salary.accrual_type_bonus')
        cls.Types = cls.env['hr.bonus.type'].with_context(active_test=False)

    def _type(self, code):
        return self.Types.search([('company_id', '=', self.company.id), ('code', '=', code)])

    def _old_columns(self, settings):
        """The tax settings columns as the module had them before, with
        `settings` {code: (pdfo, military tax, esv, 4df)} for the types of the
        company and the settings of BONUS for the others. A database updated
        from the earlier version still has the columns: the migration keeps
        them."""
        cr = self.env.cr
        cr.execute("""
            ALTER TABLE hr_bonus_type
                ADD COLUMN IF NOT EXISTS is_taxable_pdfo boolean,
                ADD COLUMN IF NOT EXISTS is_military_tax boolean,
                ADD COLUMN IF NOT EXISTS is_esv_base boolean,
                ADD COLUMN IF NOT EXISTS d4_income_type varchar
        """)
        bonus = self.accrual_bonus
        cr.execute("""
            UPDATE hr_bonus_type SET is_taxable_pdfo = %s, is_military_tax = %s,
                   is_esv_base = %s, d4_income_type = %s
        """, (bonus.is_taxable_pdfo, bonus.is_military_tax, bonus.is_esv_base, bonus.d4_income_type))
        for code, values in settings.items():
            cr.execute("""
                UPDATE hr_bonus_type SET is_taxable_pdfo = %s, is_military_tax = %s,
                       is_esv_base = %s, d4_income_type = %s
                 WHERE company_id = %s AND code = %s
            """, (*values, self.company.id, code))

    def test_settings_of_bonus_keep_bonus(self):
        self._old_columns({})
        _migration().migrate(self.env.cr, '20.0.1.1.0')
        self.assertEqual(self._type('PERFORMANCE').accrual_type_id, self.accrual_bonus)

    def test_other_settings_get_an_accrual_type_with_them(self):
        """Types with settings other than BONUS get an accrual type of the
        bonus category with the same settings, one for the same settings."""
        no_military = (True, False, True, '101')
        self._old_columns({'QUARTERLY': no_military, 'ANNUAL': no_military})
        _migration().migrate(self.env.cr, '20.0.1.1.0')
        quarterly, annual = self._type('QUARTERLY'), self._type('ANNUAL')
        accrual_type = quarterly.accrual_type_id
        self.assertNotEqual(accrual_type, self.accrual_bonus)
        self.assertEqual(annual.accrual_type_id, accrual_type)
        self.assertEqual(accrual_type.category, 'bonus')
        self.assertEqual(
            (accrual_type.is_taxable_pdfo, accrual_type.is_military_tax,
             accrual_type.is_esv_base, accrual_type.d4_income_type),
            no_military)
        # One accrual type for these settings: made now, or found if there is one already
        self.assertEqual(self.env['hr.accrual.type'].search_count([
            ('category', '=', 'bonus'), ('is_taxable_pdfo', '=', True), ('is_military_tax', '=', False),
            ('is_esv_base', '=', True), ('d4_income_type', '=', '101'),
        ]), 1)
        self.assertEqual(self._type('PERFORMANCE').accrual_type_id, self.accrual_bonus)

    def test_running_again_makes_nothing_new(self):
        self._old_columns({'QUARTERLY': (True, False, True, '101')})
        _migration().migrate(self.env.cr, '20.0.1.1.0')
        count = self.env['hr.accrual.type'].search_count([])
        _migration().migrate(self.env.cr, '20.0.1.1.0')
        self.assertEqual(self.env['hr.accrual.type'].search_count([]), count)

    def test_without_the_old_columns_nothing_changes(self):
        # A database installed with this version has no such columns
        self.env.cr.execute("""
            ALTER TABLE hr_bonus_type
                DROP COLUMN IF EXISTS is_taxable_pdfo, DROP COLUMN IF EXISTS is_military_tax,
                DROP COLUMN IF EXISTS is_esv_base, DROP COLUMN IF EXISTS d4_income_type
        """)
        self._type('QUARTERLY').accrual_type_id = self.accrual_bonus.copy({'code': 'BONUS_KEEP_TEST'})
        kept = self._type('QUARTERLY').accrual_type_id
        _migration().migrate(self.env.cr, '20.0.1.1.0')
        self.assertEqual(self._type('QUARTERLY').accrual_type_id, kept)
