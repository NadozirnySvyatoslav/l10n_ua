"""Salaries in coefficients of a base value (CMU Resolution No 1078, #323).

From 1 September 2026 a teacher of a state or communal institution is paid
the base value of 28 885 UAH times the coefficient of the position, instead of
a grade of the Unified Tariff Grid. The periods before that date keep the
grid salary.
"""

from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPayScheme(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.uah = cls.env.ref('base.UAH')
        cls.company = cls.env['res.company'].create({
            'name': 'Ліцей №1', 'currency_id': cls.uah.id})
        cls.env = cls.env(context=dict(
            cls.env.context, allowed_company_ids=[cls.company.id]))
        cls.teacher_top = cls.env.ref('l10n_ua_hr_base.pay_scheme_1078_ped_39')
        cls.teacher_none = cls.env.ref('l10n_ua_hr_base.pay_scheme_1078_ped_36')
        cls.department = cls.env['hr.department'].create({
            'name': 'Педагогічний колектив', 'company_id': cls.company.id})
        cls.job = cls.env['hr.job'].create({
            'name': 'Вчитель', 'company_id': cls.company.id})

    def test_data_follows_the_act(self):
        base = self.env.ref('l10n_ua_hr_base.pay_base_value_2026_09')
        self.assertEqual(base.date_from, date(2026, 9, 1))
        self.assertEqual(base.amount, 28885.0)
        self.assertEqual(self.teacher_top.name, 'спеціаліст вищої категорії')
        self.assertIn('Вчителі всіх спеціальностей', self.teacher_top.group_name)
        self.assertEqual(self.teacher_top.coefficient, 0.52)
        self.assertEqual(self.teacher_none.coefficient, 0.48)
        rector = self.env.ref('l10n_ua_hr_base.pay_scheme_1078_he_01')
        self.assertEqual(rector.coefficient, 0.99)
        pedagogical = self.env.ref('l10n_ua_hr_base.pay_scheme_1078_pedagogical')
        self.assertEqual(len(pedagogical.line_ids), 55)
        self.assertEqual(len(rector.scheme_id.line_ids), 20)
        hourly = self.env.ref('l10n_ua_hr_base.pay_scheme_1078_hourly')
        self.assertEqual(hourly.date_from, date(2027, 1, 1),
                         'hourly rates apply from 1 January 2027 (p. 2.4)')
        self.assertEqual(len(hourly.line_ids), 12)

    def test_amount_is_rounded_half_up_to_a_hryvnia(self):
        # 28 885 × 0.52 = 15 020.20 → 15 020; × 0.49 = 14 153.65 → 14 154;
        # × 0.63 = 18 197.55 → 18 198 (note 1: 0.5 and above goes up).
        self.assertEqual(self.teacher_top._amount_on(date(2026, 9, 1)), 15020.0)
        cat2 = self.env.ref('l10n_ua_hr_base.pay_scheme_1078_ped_37')
        self.assertEqual(cat2._amount_on(date(2026, 9, 1)), 14154.0)
        head = self.env.ref('l10n_ua_hr_base.pay_scheme_1078_ped_01')
        self.assertEqual(head._amount_on(date(2026, 10, 1)), 18198.0)
        hourly = self.env.ref('l10n_ua_hr_base.pay_scheme_1078_hourly_08')
        self.assertEqual(hourly._amount_on(date(2027, 1, 1)), 318.0)  # 1.1 %

    def test_base_value_is_read_for_the_date(self):
        self.env['hr.pay.base.value'].create({
            'date_from': date(2027, 1, 1), 'amount': 30000.0})
        self.assertEqual(self.teacher_top._amount_on(date(2026, 12, 31)), 15020.0)
        self.assertEqual(self.teacher_top._amount_on(date(2027, 1, 1)), 15600.0)

    def test_scheme_refused_before_it_applies(self):
        with self.assertRaises(ValidationError):
            self.teacher_top._amount_on(date(2026, 8, 31))

    def _staffing(self, date_from, **vals):
        return self.env['hr.staffing.table'].create({
            'company_id': self.company.id,
            'department_id': self.department.id,
            'job_id': self.job.id,
            'date_from': date_from,
            'state': 'approved',
            **vals,
        })

    def test_staffing_line_keeps_the_grid_before_september(self):
        """The case of the issue: one position, two periods, two rules."""
        self._staffing(date(2026, 1, 1), salary=9500.0)
        september = self._staffing(
            date(2026, 9, 1), pay_scheme_line_id=self.teacher_top.id)
        self.assertEqual(september.salary, 15020.0)
        self.assertEqual(september.pay_scheme_salary, 15020.0)

        employee = self.env['hr.employee'].create({
            'name': 'Коваленко Ірина', 'company_id': self.company.id})
        version = employee.version_id
        version.write({
            'department_id': self.department.id, 'job_id': self.job.id,
            'wage': 0.0, 'date_version': date(2026, 1, 1),
            'contract_date_start': date(2026, 1, 1)})
        self.assertEqual(version._l10n_ua_effective_wage(date(2026, 8, 31)), 9500.0)
        self.assertEqual(version._l10n_ua_effective_wage(date(2026, 9, 1)), 15020.0)

    def test_staffing_line_with_scheme_before_it_applies_is_refused(self):
        with self.assertRaises(ValidationError):
            self._staffing(date(2026, 8, 1), salary=9500.0,
                           pay_scheme_line_id=self.teacher_top.id)
        line = self._staffing(date(2026, 8, 1), salary=9500.0)
        with self.assertRaises(ValidationError):
            line.pay_scheme_line_id = self.teacher_top

    def test_staffing_salary_stays_editable(self):
        # P. 7 and 8 let the institution or its founder set the concrete
        # salary; the scheme fills it, it does not lock it.
        line = self._staffing(date(2026, 9, 1), salary=16000.0,
                              pay_scheme_line_id=self.teacher_top.id)
        self.assertEqual(line.salary, 16000.0)
        self.assertEqual(line.pay_scheme_salary, 15020.0)

    def test_version_from_september_takes_the_scheme_wage(self):
        employee = self.env['hr.employee'].create({
            'name': 'Шевченко Олег', 'company_id': self.company.id})
        old = employee.version_id
        old.write({'wage': 9500.0, 'date_version': date(2026, 1, 1),
                   'contract_date_start': date(2026, 1, 1)})
        new = employee.create_version({
            'date_version': date(2026, 9, 1),
            'pay_scheme_line_id': self.teacher_none.id,
        })
        # 28 885 × 0.48 = 13 864.80 → 13 865.
        self.assertEqual(new.wage, 13865.0)
        self.assertEqual(old.wage, 9500.0, 'the period before keeps its wage')
        self.assertFalse(old.pay_scheme_line_id)
        # Category changes: the wage follows the new position.
        new.pay_scheme_line_id = self.teacher_top
        self.assertEqual(new.wage, 15020.0)
        with self.assertRaises(ValidationError):
            old.pay_scheme_line_id = self.teacher_top

    def test_employee_form_fills_the_wage(self):
        employee = self.env['hr.employee'].create({
            'name': 'Бондар Марія', 'company_id': self.company.id})
        employee.version_id.date_version = date(2026, 9, 1)
        with Form(employee) as form:
            form.pay_scheme_line_id = self.teacher_top
            self.assertEqual(form.pay_scheme_salary, 15020.0)
            self.assertEqual(form.wage, 15020.0)
        self.assertEqual(employee.version_id.wage, 15020.0)

    # --- Похідні оклади (#417) ---

    def test_assistant_educator_10_percent_below_specialist(self):
        """Примітка 4: оклад помічника вихователя — на 10 % нижче окладу
        вихователя-спеціаліста. Від округленого окладу 13 865 (0,48): 12 478,50 →
        12 479. Коефіцієнт 0,432 дав би 12 478 — інший оклад, ніж за приміткою."""
        line = self._staffing(date(2026, 9, 1), pay_scheme_line_id=self.teacher_none.id,
                              pay_scheme_reduction=10.0)
        self.assertEqual(line.salary, 12479.0)
        self.assertEqual(line.pay_scheme_salary, 12479.0)

    def test_deputy_reduction_chosen_by_employer(self):
        line = self._staffing(date(2026, 9, 1), pay_scheme_line_id=self.teacher_top.id)
        self.assertEqual(line.salary, 15020.0)
        # Заступник: на 7 % нижче — 13 968,60 → 13 969.
        line.pay_scheme_reduction = 7.0
        self.assertEqual(line.salary, 13969.0)

    def test_version_reduction(self):
        employee = self.env['hr.employee'].create({
            'name': 'Мельник Ганна', 'company_id': self.company.id})
        employee.version_id.write({'date_version': date(2026, 1, 1),
                                   'contract_date_start': date(2026, 1, 1)})
        new = employee.create_version({
            'date_version': date(2026, 9, 1),
            'pay_scheme_line_id': self.teacher_none.id,
            'pay_scheme_reduction': 10.0,
        })
        self.assertEqual(new.wage, 12479.0)
        new.pay_scheme_reduction = 0.0
        self.assertEqual(new.wage, 13865.0)

    def test_reduction_range(self):
        with self.assertRaises(Exception), self.cr.savepoint():
            self._staffing(date(2026, 9, 1), pay_scheme_line_id=self.teacher_top.id,
                           pay_scheme_reduction=100.0)

    # --- Вид похідної посади (#417, К2–К5) ---

    def _derived(self, kind, reduction, scheme_line=None, **vals):
        return self._staffing(
            date(2026, 9, 1), state='draft', pay_scheme_derived=kind,
            pay_scheme_line_id=(scheme_line or self.teacher_top).id,
            pay_scheme_reduction=reduction, **vals)

    def _position_for(self, kind):
        """Помічник вихователя — лише від «спеціаліст (без категорії)» (К16)."""
        return self.teacher_none if kind == 'assistant_educator' else self.teacher_top

    def test_derived_post_range_is_enforced(self):
        """К3: відсоток поза діапазоном виду посади відхиляється з назвою
        діапазону і норми (пп. 2 п. 2 / примітка 4 № 1078)."""
        refused = [('deputy_ped', 12.0, '5–10', 'subp. 2 p. 2'),
                   ('deputy_ped', 4.0, '5–10', 'subp. 2 p. 2'),
                   ('deputy_other', 31.0, '20–30', 'subp. 2 p. 2'),
                   ('assistant_head', 29.0, '30–40', 'subp. 2 p. 2'),
                   ('assistant_educator', 9.0, '10', 'note 4')]
        for kind, reduction, span, basis in refused:
            with self.subTest(kind=kind, reduction=reduction), \
                    self.assertRaises(ValidationError) as caught, \
                    self.cr.savepoint():
                self._derived(kind, reduction, scheme_line=self._position_for(kind))
            self.assertIn(span, str(caught.exception))
            self.assertIn(basis, str(caught.exception))
        for kind, reduction in [('deputy_ped', 5.0), ('deputy_ped', 10.0),
                                ('deputy_other', 25.0), ('assistant_head', 30.0),
                                ('assistant_head', 40.0)]:
            with self.subTest(kind=kind, reduction=reduction):
                self.assertEqual(self._derived(kind, reduction).pay_scheme_reduction,
                                 reduction)

    def test_derived_post_error_is_translated(self):
        """К3/К1: користувач з uk_UA бачить помилку українською (у .po
        записи коду мають позначку `#. odoo-python`)."""
        self.env['res.lang']._activate_lang('uk_UA')
        uk = self.env(context=dict(self.env.context, lang='uk_UA'))
        cases = [('assistant_educator', 9.0, 'примітка 4'),
                 ('deputy_ped', 12.0, 'пп. 2 п. 2')]
        for kind, reduction, basis in cases:
            with self.subTest(kind=kind), self.assertRaises(ValidationError) as caught, \
                    self.cr.savepoint():
                self.env['hr.staffing.table'].with_env(uk).create({
                    'company_id': self.company.id, 'department_id': self.department.id,
                    'job_id': self.job.id, 'date_from': date(2026, 9, 1), 'state': 'draft',
                    'pay_scheme_derived': kind,
                    'pay_scheme_line_id': self._position_for(kind).id,
                    'pay_scheme_reduction': reduction})
            self.assertIn(basis, str(caught.exception))
            self.assertIn('нижче окладу посади', str(caught.exception))

    def test_derived_post_checked_on_write(self):
        line = self._derived('deputy_other', 25.0)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            line.pay_scheme_reduction = 15.0
        line.pay_scheme_derived = False
        line.pay_scheme_reduction = 15.0  # без виду — як до змін (К11)
        self.assertEqual(line.pay_scheme_reduction, 15.0)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            line.pay_scheme_derived = 'deputy_ped'

    def test_assistant_educator_fills_position_and_percent(self):
        """К4: вид «помічник вихователя» підставляє «спеціаліст (без
        категорії)» і 10 %; оклад 12 479, а не 12 478."""
        line = self._staffing(date(2026, 9, 1), state='draft',
                              pay_scheme_derived='assistant_educator')
        self.assertEqual(line.pay_scheme_line_id, self.teacher_none)
        self.assertEqual(line.pay_scheme_reduction, 10.0)
        self.assertEqual(line.salary, 12479.0)
        other = self._staffing(date(2026, 9, 1), state='draft',
                               pay_scheme_line_id=self.teacher_top.id)
        other.pay_scheme_derived = 'assistant_educator'
        self.assertEqual(other.pay_scheme_line_id, self.teacher_none)
        self.assertEqual(other.salary, 12479.0)

    def test_assistant_educator_form(self):
        with Form(self.env['hr.staffing.table']) as form:
            form.company_id = self.company
            form.department_id = self.department
            form.job_id = self.job
            form.date_from = date(2026, 9, 1)
            form.pay_scheme_derived = 'assistant_educator'
            self.assertEqual(form.pay_scheme_line_id, self.teacher_none)
            self.assertEqual(form.pay_scheme_reduction, 10.0)
            self.assertEqual(form.salary, 12479.0)

    # --- Помічник вихователя: лише посада ped_36 (#417, К16–К17) ---

    def _uk(self):
        self.env['res.lang']._activate_lang('uk_UA')
        return self.env(context=dict(self.env.context, lang='uk_UA'))

    def _assert_position_refused(self, caught):
        text = str(caught.exception)
        self.assertIn('примітка 4', text)
        self.assertIn('оклад визначається лише від посади', text)
        self.assertIn(self.teacher_none.with_env(self._uk()).display_name, text)

    def test_assistant_educator_other_position_refused_staffing(self):
        """К16: вид «помічник вихователя» з посадою 0,63 замість ped_36 —
        збереження відхиляється, і при створенні, і при зміні посади."""
        head = self.env.ref('l10n_ua_hr_base.pay_scheme_1078_ped_01')
        Staffing = self.env['hr.staffing.table'].with_env(self._uk())
        with self.assertRaises(ValidationError) as caught, self.cr.savepoint():
            Staffing.create({
                'company_id': self.company.id, 'department_id': self.department.id,
                'job_id': self.job.id, 'date_from': date(2026, 9, 1),
                'state': 'draft', 'pay_scheme_derived': 'assistant_educator',
                'pay_scheme_line_id': head.id, 'pay_scheme_reduction': 10.0})
        self._assert_position_refused(caught)
        line = self._staffing(date(2026, 9, 1), state='draft',
                              pay_scheme_derived='assistant_educator')
        with self.assertRaises(ValidationError) as caught, self.cr.savepoint():
            line.with_env(self._uk()).pay_scheme_line_id = head
        self._assert_position_refused(caught)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            line.pay_scheme_line_id = False
        self.assertEqual(line.pay_scheme_line_id, self.teacher_none)
        self.assertEqual(line.salary, 12479.0)

    def test_assistant_educator_other_position_refused_version(self):
        """К16 на hr.version: створення і зміна посади відхиляються."""
        head = self.env.ref('l10n_ua_hr_base.pay_scheme_1078_ped_01')
        employee = self.env['hr.employee'].create({
            'name': 'Литвин Оксана', 'company_id': self.company.id})
        employee.version_id.write({'date_version': date(2026, 1, 1),
                                   'contract_date_start': date(2026, 1, 1)})
        with self.assertRaises(ValidationError) as caught, self.cr.savepoint():
            employee.with_env(self._uk()).create_version({
                'date_version': date(2026, 9, 1),
                'pay_scheme_derived': 'assistant_educator',
                'pay_scheme_line_id': head.id})
        self._assert_position_refused(caught)
        new = employee.create_version({
            'date_version': date(2026, 9, 1),
            'pay_scheme_derived': 'assistant_educator'})
        with self.assertRaises(ValidationError) as caught, self.cr.savepoint():
            new.with_env(self._uk()).pay_scheme_line_id = head
        self._assert_position_refused(caught)
        self.assertEqual(new.pay_scheme_line_id, self.teacher_none)
        self.assertEqual(new.wage, 12479.0)

    def test_assistant_educator_position_readonly_until_kind_removed(self):
        """К17: з видом — посада readonly, оклад 12 479; без виду поле знову
        редаговане, інша посада з 10 % зберігається (К11)."""
        with Form(self.env['hr.staffing.table']) as form:
            form.company_id = self.company
            form.department_id = self.department
            form.job_id = self.job
            form.date_from = date(2026, 9, 1)
            form.pay_scheme_derived = 'assistant_educator'
            with self.assertRaises(AssertionError):
                form.pay_scheme_line_id = self.teacher_top
            self.assertEqual(form.pay_scheme_line_id, self.teacher_none)
            self.assertEqual(form.salary, 12479.0)
            form.pay_scheme_derived = False
            form.pay_scheme_line_id = self.teacher_top
            form.pay_scheme_reduction = 10.0
        line = form.record
        self.assertFalse(line.pay_scheme_derived)
        self.assertEqual(line.pay_scheme_line_id, self.teacher_top)
        # 15 020 × 0,9 = 13 518.
        self.assertEqual(line.salary, 13518.0)

    def test_deputy_of_school_head_salaries(self):
        """К5: заступник директора школи від окладу керівника 0,63 (18 198)."""
        head = self.env.ref('l10n_ua_hr_base.pay_scheme_1078_ped_01')
        cases = [('deputy_ped', 5.0, 17288.0), ('deputy_ped', 10.0, 16378.0),
                 ('deputy_other', 20.0, 14558.0), ('deputy_other', 30.0, 12739.0),
                 ('assistant_head', 40.0, 10919.0)]
        for kind, reduction, salary in cases:
            with self.subTest(reduction=reduction):
                line = self._derived(kind, reduction, scheme_line=head)
                self.assertEqual(line.salary, salary)
        big = self.env.ref('l10n_ua_hr_base.pay_scheme_1078_ped_03')
        self.assertEqual(big.coefficient, 0.69)
        self.assertEqual(self._derived('deputy_ped', 10.0, scheme_line=big).salary,
                         17938.0)

    def test_version_derived_post(self):
        employee = self.env['hr.employee'].create({
            'name': 'Ткаченко Олена', 'company_id': self.company.id})
        employee.version_id.write({'date_version': date(2026, 1, 1),
                                   'contract_date_start': date(2026, 1, 1)})
        new = employee.create_version({
            'date_version': date(2026, 9, 1),
            'pay_scheme_derived': 'assistant_educator',
        })
        self.assertEqual(new.pay_scheme_line_id, self.teacher_none)
        self.assertEqual(new.wage, 12479.0)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            new.write({'pay_scheme_derived': 'deputy_ped',
                       'pay_scheme_reduction': 12.0})
        new.write({'pay_scheme_derived': 'deputy_ped',
                   'pay_scheme_line_id': self.teacher_top.id,
                   'pay_scheme_reduction': 7.0})
        self.assertEqual(new.wage, 13969.0)

    def test_help_names_the_three_groups(self):
        """К1: help перелічує групи пп. 2 п. 2 і примітку 4."""
        for model in ('hr.staffing.table', 'hr.version'):
            text = self.env[model]._fields['pay_scheme_reduction'].help
            for part in ('5–10 %', '20–30 %', '30–40 %', 'chief accountants',
                         'assistants to the heads', 'Note 4', 'no category'):
                self.assertIn(part, text, model)
