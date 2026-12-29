"""Tests for hr.version Ukrainian extensions — HR-1,2,3,4 from HR_UKRAINE.md.

Tests cover:
- Contract type and work mode fields
- Probation period computation
- Work rate validation
- Total wage computation (base + allowances)
- Work conditions and additional vacation days
- Diia.City employee flag
"""

from datetime import date
from odoo.exceptions import UserError
from odoo.tests import tagged
from .common import ContractTestCase


@tagged('post_install', '-at_install')
class TestHrVersion(ContractTestCase):
    """Test hr.version Ukrainian contract extensions."""

    def test_version_creation_defaults(self):
        """Version should have correct Ukrainian defaults."""
        version = self._create_version()
        self.assertEqual(version.contract_type_ua, 'permanent')
        self.assertEqual(version.employment_type_ua, 'primary')
        self.assertEqual(version.work_rate, 1.0)
        # Тижнева норма живе у штатному календарі версії, не на версії (#213)
        self.assertEqual(version.scheduled_hours_week, 40.0)

    def test_version_contract_types(self):
        """All 9 Ukrainian contract types should be valid."""
        types = ['permanent', 'fixed_term', 'contract', 'civil',
                 'gig', 'author', 'seasonal', 'temporary', 'non_fixed_hours']
        for ct in types:
            version = self._create_version(contract_type_ua=ct)
            self.assertEqual(version.contract_type_ua, ct)

    def test_probation_end_date_computation(self):
        """Probation end date = start + days."""
        version = self._create_version(
            contract_date_start=date(2025, 3, 1),
            probation_period_days=90,
        )
        self.assertTrue(version.probation_end_date)
        self.assertEqual(version.probation_end_date, date(2025, 5, 30))

    def test_probation_zero_days(self):
        """Zero probation days should result in no end date."""
        version = self._create_version(probation_period_days=0)
        self.assertFalse(version.probation_end_date)

    def test_work_rate_part_time(self):
        """Part-time work rate 0.5 should be valid."""
        version = self._create_version(work_rate=0.5)
        self.assertEqual(version.work_rate, 0.5)

    def test_employment_type_ua_default(self):
        """A version is a primary job unless told otherwise."""
        version = self.env['hr.version'].create({
            'employee_id': self._create_employee().id,
            'date_version': date(2025, 6, 1),
            'company_id': self.company.id,
        })
        self.assertEqual(version.employment_type_ua, 'primary')

    def test_employment_type_ua_values(self):
        """All three kinds of employment should be storable."""
        for basis in ('primary', 'internal', 'external'):
            version = self._create_version(employment_type_ua=basis)
            self.assertEqual(version.employment_type_ua, basis)

    def test_employment_type_ua_on_employee(self):
        """The card should expose the version field as related."""
        employee = self._create_employee()
        version = self._create_version(
            employee=employee, employment_type_ua='external')
        employee.write({'current_version_id': version.id})
        employee.invalidate_recordset()
        self.assertEqual(employee.employment_type_ua, 'external')

    def test_total_wage_no_allowances(self):
        """Total wage with no allowances equals base wage."""
        version = self._create_version(wage=30000)
        self.assertEqual(version.total_wage, 30000)
        self.assertEqual(version.total_allowances, 0)

    def test_total_wage_with_allowances(self):
        """Total wage should include active allowances."""
        version = self._create_version(wage=25000)
        self.env['hr.version.allowance'].create({
            'version_id': version.id,
            'allowance_type_id': self.allowance_seniority.id,
            'calculation_method': 'fixed',
            'amount': 5000,
        })
        version.invalidate_recordset()
        self.assertEqual(version.total_allowances, 5000)
        self.assertEqual(version.total_wage, 30000)

    def test_work_conditions_normal(self):
        """Normal conditions should give 0 additional vacation days."""
        version = self._create_version(work_conditions='normal')
        self.assertEqual(version.additional_vacation_days, 0)

    def test_work_conditions_hazardous(self):
        """Hazardous conditions should give additional vacation days."""
        version = self._create_version(work_conditions='hazardous')
        self.assertGreater(version.additional_vacation_days, 0)
        self.assertLessEqual(version.additional_vacation_days, 35)

    def test_diia_city_employee(self):
        """Diia.City flag should be stored on version."""
        version = self._create_version(
            contract_type_ua='gig',
            diia_city_employee=True,
        )
        self.assertTrue(version.diia_city_employee)

    def test_employee_related_fields(self):
        """Employee should expose version fields as related."""
        employee = self._create_employee()
        version = self._create_version(
            employee=employee,
            contract_type_ua='fixed_term',
            work_rate=0.5,
        )
        employee.write({'current_version_id': version.id})
        employee.invalidate_recordset()
        self.assertEqual(employee.contract_type_ua, 'fixed_term')
        self.assertEqual(employee.work_rate, 0.5)

    def test_termination_reason_reference(self):
        """Termination reason should link to version."""
        reason = self.env['hr.termination.reason'].create({
            'name': 'За власним бажанням',
            'article': '38',
            'category': 'own_will',
        })
        version = self._create_version(
            termination_reason_ua_id=reason.id,
        )
        self.assertEqual(version.termination_reason_ua_id.article, '38')

    def test_termination_reason_war_2136_records_present(self):
        """ЗУ 2136-IX ст. 5 і ст. 6 — повинні бути у data-fixture (#93)."""
        art5 = self.env.ref(
            'l10n_ua_hr_contract.termination_reason_war_2136_art5',
            raise_if_not_found=False,
        )
        art6 = self.env.ref(
            'l10n_ua_hr_contract.termination_reason_war_2136_art6',
            raise_if_not_found=False,
        )
        self.assertTrue(art5, 'ст. 5 ЗУ 2136-IX must be in data fixture')
        self.assertTrue(art6, 'ст. 6 ЗУ 2136-IX must be in data fixture')
        self.assertEqual(art5.category, 'own_will')
        self.assertEqual(art6.category, 'employer_initiative')
        self.assertTrue(art5.description_html)
        self.assertTrue(art6.description_html)
        # ст. 6 has 10-day notice (war-time accelerated termination)
        self.assertEqual(art6.notice_days, 10)

    def test_termination_reason_kzpp_additional_records(self):
        """КЗпП ст. 38¹, 38², 41 п.1.1-1.5, 43¹, 46 — повинні бути у data-fixture (#94)."""
        for xml_id in [
            'termination_reason_38_1',
            'termination_reason_38_2',
            'termination_reason_41_p11',
            'termination_reason_41_p12',
            'termination_reason_41_p13',
            'termination_reason_41_p14',
            'termination_reason_41_p15',
            'termination_reason_43_1',
            'termination_reason_46',
        ]:
            rec = self.env.ref(f'l10n_ua_hr_contract.{xml_id}', raise_if_not_found=False)
            self.assertTrue(rec, f'{xml_id} must be in data fixture')
            self.assertTrue(rec.description_html, f'{xml_id} must have description_html')

    def test_termination_reason_special_flags(self):
        """Boolean fields requires_union_consent / is_suspension must be set on appropriate records."""
        # ст. 43¹ — звільнення без згоди профспілки → requires_union_consent=False
        art_43_1 = self.env.ref('l10n_ua_hr_contract.termination_reason_43_1')
        self.assertFalse(art_43_1.requires_union_consent)
        self.assertFalse(art_43_1.is_suspension)

        # ст. 46 — відсторонення (не звільнення) → is_suspension=True
        art_46 = self.env.ref('l10n_ua_hr_contract.termination_reason_46')
        self.assertTrue(art_46.is_suspension)


@tagged('post_install', '-at_install')
class TestHrVersionTariffGrade(ContractTestCase):
    """A version may only use a tariff grade of its own company."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_b = cls.env['res.company'].create({'name': 'Tariff Grade Test Company B'})
        common = {'name': 'Grade 3', 'grade': 3, 'coefficient': 1.18,
                  'hourly_rate': 177.0, 'date_from': date(2025, 1, 1),
                  'date_to': date(2025, 12, 31)}
        Grade = cls.env['hr.tariff.grade']
        # Whatever the companies already have for grade 3 — the typical set of
        # a fresh database or the grades a migration gave them — is archived,
        # so the periods below do not overlap it.
        Grade.search([
            ('company_id', 'in', (cls.company | cls.company_b).ids),
            ('grade', '=', 3),
        ]).action_archive()
        cls.grade_a = Grade.create(dict(common, company_id=cls.company.id))
        cls.grade_b = Grade.create(dict(common, company_id=cls.company_b.id))

    def test_grade_of_own_company_is_accepted(self):
        version = self._create_version(tariff_grade_id=self.grade_a.id)
        self.assertEqual(version.tariff_grade_id, self.grade_a)

    def test_grade_of_another_company_is_refused(self):
        with self.assertRaises(UserError):
            self._create_version(tariff_grade_id=self.grade_b.id)
        version = self._create_version(tariff_grade_id=self.grade_a.id)
        with self.assertRaises(UserError):
            version.company_id = self.company_b
