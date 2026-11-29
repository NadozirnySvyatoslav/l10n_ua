"""Schemes of salaries in coefficients of a base value.

CMU Resolution No 1078 of 31.08.2026 takes the pedagogical and academic staff
of state and communal education out of the Unified Tariff Grid (Resolution
No 1298): from 1 September 2026 their salary is the base value (28 885 UAH)
times the coefficient of the position. The grid stays where it was — for the
rest of the budget sector and for local-budget institutions that have not
moved yet — so the two live side by side, and a position is paid by the
scheme only from the day the scheme applies.

The base value is a dated parameter, not a constant: the act states it per
date, and the next one will state another. A salary is always read for a date.
"""

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_round

# Види похідних посад (#417): оклад нижче окладу посади за схемою.
# пп. 2 п. 2 ПКМУ № 1078 дає діапазон, у межах якого відсоток обирає
# роботодавець (п. 7); примітка 4 до схеми — рівно 10 %.
DERIVED_POSTS = [
    ('deputy_ped', 'Deputy head, pedagogical post (5–10 %)'),
    ('deputy_other', 'Deputy head, non-pedagogical post; chief accountant; '
                     'head of a planning and finance department (20–30 %)'),
    ('assistant_head', 'Assistant to the head of the institution (30–40 %)'),
    ('assistant_educator', 'Assistant educator (10 %)'),
]
DERIVED_RANGES = {
    'deputy_ped': (5.0, 10.0),
    'deputy_other': (20.0, 30.0),
    'assistant_head': (30.0, 40.0),
    'assistant_educator': (10.0, 10.0),
}
ASSISTANT_EDUCATOR_POSITION = 'l10n_ua_hr_base.pay_scheme_1078_ped_36'

REDUCTION_HELP = (
    'For a salary set below the salary of the chosen position (CMU Resolution '
    'No 1078, subp. 2 p. 2): 5–10 % below the head — deputy heads of '
    'institutions of education and of their units whose posts are '
    'pedagogical (academic); 20–30 % — such deputies whose posts are not '
    'pedagogical, heads of planning and finance departments, chief '
    'accountants; 30–40 % — assistants to the heads of institutions. The '
    'employer picks the figure within the range (p. 7). Note 4: an assistant '
    'educator is paid 10 % below an educator-specialist (no category). The '
    'reduction is taken from the rounded salary of the position and rounded '
    'again to a whole hryvnia.')
DERIVED_HELP = (
    'The kind of a derived post limits the reduction to the range of CMU '
    'Resolution No 1078 (subp. 2 p. 2, note 4). Empty: any reduction from 0 to '
    '100 %. An assistant educator takes the position "specialist (no '
    'category)" and 10 %.')


def _check_derived_reduction(records):
    """Refuse a derived post the act does not allow.

    An assistant educator: note 4 fixes both the figure and the position it
    is taken from, so another position is refused, not silently replaced — an
    import must not change data unnoticed (#417, К16). Other kinds: the
    reduction must lie in the range of the kind.
    """
    for record in records:
        kind = record.pay_scheme_derived
        if not kind:
            continue
        env = record.env
        label = dict(record._fields['pay_scheme_derived']
                     ._description_selection(env))[kind]
        if kind == 'assistant_educator':
            position = env.ref(ASSISTANT_EDUCATOR_POSITION,
                               raise_if_not_found=False)
            if position and record.pay_scheme_line_id != position:
                raise ValidationError(env._(
                    '%(kind)s: the salary is taken only from the position '
                    '"%(position)s" (CMU Resolution No 1078, note 4); '
                    '"%(given)s" is given.', kind=label,
                    position=position.display_name,
                    given=record.pay_scheme_line_id.display_name
                    or env._('no position')))
        low, high = DERIVED_RANGES[kind]
        if low <= record.pay_scheme_reduction <= high:
            continue
        if low == high:
            raise ValidationError(env._(
                '%(kind)s: the salary is exactly %(low)s %% below the salary of '
                'the position (CMU Resolution No 1078, note 4); %(value)s %% is '
                'given.', kind=label, low=f'{low:g}',
                value=f'{record.pay_scheme_reduction:g}'))
        raise ValidationError(env._(
            '%(kind)s: the salary is %(low)s–%(high)s %% below the salary of '
            'the position (CMU Resolution No 1078, subp. 2 p. 2); %(value)s %% '
            'is given.', kind=label, low=f'{low:g}',
            high=f'{high:g}', value=f'{record.pay_scheme_reduction:g}'))


def _derived_defaults(env, vals):
    """An assistant educator: 10 % below "specialist (no category)"."""
    if vals.get('pay_scheme_derived') == 'assistant_educator':
        vals.setdefault('pay_scheme_reduction', 10.0)
        position = env.ref(ASSISTANT_EDUCATOR_POSITION, raise_if_not_found=False)
        if position and not vals.get('pay_scheme_line_id'):
            vals['pay_scheme_line_id'] = position.id
    return vals


class HrPayBaseValue(models.Model):
    """Базова величина для визначення посадових окладів, на період."""
    _name = 'hr.pay.base.value'
    _description = 'Pay Base Value'
    _order = 'date_from desc'
    _rec_name = 'date_from'

    date_from = fields.Date(string='Valid From', required=True)
    amount = fields.Monetary(
        string='Base Value', currency_field='currency_id', required=True)
    currency_id = fields.Many2one(
        'res.currency', string='Currency', required=True,
        default=lambda self: self.env.ref('base.UAH', raise_if_not_found=False))
    legal_basis = fields.Char(string='Legal Basis')
    active = fields.Boolean(default=True)

    _date_from_active_uniq = models.UniqueIndex(
        '(date_from) WHERE active',
        'There is already a base value starting on this date.',
    )

    @api.constrains('amount')
    def _check_amount(self):
        for value in self:
            if value.amount <= 0:
                raise ValidationError(self.env._(
                    'The base value from %(date)s must be positive.',
                    date=value.date_from))

    @api.depends('date_from', 'amount')
    def _compute_display_name(self):
        for value in self:
            value.display_name = f'{value.amount:.2f} ({value.date_from})' \
                if value.date_from else ''

    @api.model
    def _value_on(self, on_date):
        """The base value in force on `on_date`, or an empty record."""
        if not on_date:
            return self.browse()
        return self.sudo().search(
            [('date_from', '<=', on_date)], order='date_from desc', limit=1)


class HrPayScheme(models.Model):
    """A scheme of salaries (or hourly rates) in coefficients."""
    _name = 'hr.pay.scheme'
    _description = 'Pay Scheme'
    _order = 'date_from desc, sequence, id'

    name = fields.Char(string='Name', required=True, translate=True)
    sequence = fields.Integer(default=10)
    kind = fields.Selection([
        ('salary', 'Monthly Salaries'),
        ('hourly', 'Hourly Rates'),
    ], string='Kind', required=True, default='salary',
        help='Monthly salaries: base value × coefficient is the salary of a '
             'position. Hourly rates: base value × coefficient is the rate of '
             'one hour of teaching.')
    date_from = fields.Date(
        string='Applies From', required=True,
        help='No position is paid by this scheme for a period before this '
             'date: until then the Unified Tariff Grid applies.')
    legal_basis = fields.Char(string='Legal Basis')
    line_ids = fields.One2many('hr.pay.scheme.line', 'scheme_id', string='Positions')
    active = fields.Boolean(default=True)


class HrPaySchemeLine(models.Model):
    """One position (or category of a position) of a scheme."""
    _name = 'hr.pay.scheme.line'
    _description = 'Pay Scheme Position'
    _order = 'scheme_id, sequence, id'

    scheme_id = fields.Many2one(
        'hr.pay.scheme', string='Scheme', required=True, ondelete='cascade',
        index=True)
    sequence = fields.Integer(default=10)
    group_name = fields.Char(
        string='Position Group',
        help='The heading of the scheme the line stands under, when the '
             'coefficient depends on a category, a size of the institution or '
             'a length of service.')
    name = fields.Char(string='Position', required=True)
    coefficient = fields.Float(
        string='Coefficient', digits=(16, 4), required=True,
        help='Multiplier of the base value. A rate the act gives in per cent '
             'of the base value is kept as a fraction: 1.2 % is 0.012.')
    kind = fields.Selection(related='scheme_id.kind', store=True)
    date_from = fields.Date(related='scheme_id.date_from', store=True)
    amount = fields.Monetary(
        string='Amount', compute='_compute_amount',
        currency_field='currency_id',
        help='Base value in force today (or on the start of a scheme that '
             'applies later) × coefficient, rounded to a whole hryvnia.')
    currency_id = fields.Many2one(
        'res.currency', compute='_compute_amount')
    active = fields.Boolean(default=True)

    @api.depends('coefficient', 'scheme_id.date_from')
    def _compute_amount(self):
        today = fields.Date.context_today(self)
        for line in self:
            # A scheme that applies later is shown at its own start.
            on_date = max(today, line.date_from) if line.date_from else today
            value = self.env['hr.pay.base.value']._value_on(on_date)
            line.currency_id = value.currency_id
            line.amount = line._amount_from(value) if value else 0.0

    @api.depends('name', 'group_name', 'coefficient')
    def _compute_display_name(self):
        for line in self:
            label = f'{line.group_name} — {line.name}' if line.group_name \
                else line.name or ''
            line.display_name = f'{label} ({line.coefficient:g})'

    def _amount_from(self, base_value, reduction=0.0):
        """Base value × coefficient, to a whole hryvnia.

        The notes to the schemes: below 0.5 is dropped, 0.5 and above is
        rounded up to one hryvnia — half up, not the banker's rounding.

        `reduction` (per cent) gives a salary set below the salary of this
        position, пп. 2 п. 2 of No 1078:
        - 5–10 % — deputy heads of institutions of education and of their
          units whose posts are pedagogical (academic);
        - 20–30 % — such deputies whose posts are not pedagogical, heads of
          planning and finance departments, chief accountants;
        - 30–40 % — assistants to the heads of institutions;
        and note 4: an assistant educator 10 % below an educator-specialist
        (no category). It is taken from the rounded salary of the position and
        rounded again — a coefficient would be off by a hryvnia.
        """
        self.ensure_one()
        amount = float_round(base_value.amount * self.coefficient,
                             precision_digits=0, rounding_method='HALF-UP')
        if reduction:
            amount = float_round(amount * (1 - reduction / 100.0),
                                 precision_digits=0, rounding_method='HALF-UP')
        return amount

    def _amount_on(self, on_date, reduction=0.0):
        """The salary (or the hourly rate) of this position on `on_date`.

        Refuses a date before the scheme applies, and a date with no base
        value in force: both would otherwise pay a figure from another period,
        or none, without a word.
        """
        self.ensure_one()
        self._check_applies_on(on_date)
        value = self.env['hr.pay.base.value']._value_on(on_date)
        if not value:
            raise ValidationError(self.env._(
                'No base value is in force on %(date)s. Enter it in Base '
                'Values before using the scheme %(scheme)s.',
                date=on_date, scheme=self.scheme_id.name))
        return self._amount_from(value, reduction)

    def _check_applies_on(self, on_date, what=None):
        self.ensure_one()
        if on_date and self.date_from and on_date < self.date_from:
            raise ValidationError(self.env._(
                '%(what)s starts on %(date)s, before the scheme %(scheme)s '
                'applies (%(start)s). For that period the Unified Tariff Grid '
                'applies: open a new period from %(start)s for the scheme.',
                what=what or self.display_name, date=on_date,
                scheme=self.scheme_id.name, start=self.date_from))


class HrStaffingTable(models.Model):
    _inherit = 'hr.staffing.table'

    pay_scheme_line_id = fields.Many2one(
        'hr.pay.scheme.line', string='Salary Scheme Position',
        domain=[('kind', '=', 'salary')], tracking=True,
        help='The position in a scheme of salaries in coefficients (CMU '
             'Resolution No 1078). The salary of the line is filled with the '
             'base value in force on its start date × the coefficient. A line '
             'before the scheme applies keeps the tariff-grid salary.')
    pay_scheme_reduction = fields.Float(
        string='Below Scheme Position, %', digits=(5, 2), tracking=True,
        help=REDUCTION_HELP)
    pay_scheme_derived = fields.Selection(
        DERIVED_POSTS, string='Derived Post', tracking=True, help=DERIVED_HELP)
    pay_scheme_salary = fields.Monetary(
        string='Scheme Salary', currency_field='currency_id',
        compute='_compute_pay_scheme_salary',
        help='Base value in force on the start date × coefficient.')

    _pay_scheme_reduction_range = models.Constraint(
        'CHECK(pay_scheme_reduction >= 0 AND pay_scheme_reduction < 100)',
        'The reduction below the scheme position must be from 0 to 100 %.',
    )

    @api.depends('pay_scheme_line_id', 'pay_scheme_reduction', 'date_from')
    def _compute_pay_scheme_salary(self):
        Base = self.env['hr.pay.base.value']
        for line in self:
            scheme = line.pay_scheme_line_id
            value = Base._value_on(line.date_from) if scheme else Base
            ok = value and not (scheme.date_from and line.date_from
                                and line.date_from < scheme.date_from)
            line.pay_scheme_salary = scheme._amount_from(
                value, line.pay_scheme_reduction) if ok else 0.0

    @api.onchange('pay_scheme_line_id', 'pay_scheme_reduction', 'date_from')
    def _onchange_pay_scheme_line_id(self):
        if self.pay_scheme_line_id and self.pay_scheme_salary:
            self.salary = self.pay_scheme_salary

    @api.onchange('pay_scheme_derived')
    def _onchange_pay_scheme_derived(self):
        if self.pay_scheme_derived == 'assistant_educator':
            vals = _derived_defaults(self.env, {
                'pay_scheme_derived': self.pay_scheme_derived})
            self.pay_scheme_line_id = vals.get('pay_scheme_line_id')
            self.pay_scheme_reduction = vals['pay_scheme_reduction']

    @api.constrains('pay_scheme_derived', 'pay_scheme_reduction',
                    'pay_scheme_line_id')
    def _check_pay_scheme_derived(self):
        _check_derived_reduction(self)

    @api.model
    def _fill_scheme_salary(self, vals, scheme_line, date_from, reduction=0.0):
        if scheme_line and 'salary' not in vals:
            vals['salary'] = scheme_line._amount_on(date_from, reduction)

    @api.model_create_multi
    def create(self, vals_list):
        SchemeLine = self.env['hr.pay.scheme.line']
        for vals in vals_list:
            _derived_defaults(self.env, vals)
            if vals.get('pay_scheme_line_id'):
                self._fill_scheme_salary(
                    vals, SchemeLine.browse(vals['pay_scheme_line_id']),
                    fields.Date.to_date(vals.get('date_from'))
                    or fields.Date.context_today(self),
                    vals.get('pay_scheme_reduction') or 0.0)
        return super().create(vals_list)

    def write(self, vals):
        vals = _derived_defaults(self.env, dict(vals))
        refill = vals.get('pay_scheme_line_id') or 'pay_scheme_reduction' in vals
        if refill and 'salary' not in vals:
            SchemeLine = self.env['hr.pay.scheme.line']
            for line in self:
                scheme_line = SchemeLine.browse(vals['pay_scheme_line_id']) \
                    if vals.get('pay_scheme_line_id') else line.pay_scheme_line_id
                line_vals = dict(vals)
                self._fill_scheme_salary(
                    line_vals, scheme_line,
                    fields.Date.to_date(vals.get('date_from')) or line.date_from,
                    vals.get('pay_scheme_reduction', line.pay_scheme_reduction) or 0.0)
                super(HrStaffingTable, line).write(line_vals)
            return True
        return super().write(vals)

    @api.constrains('pay_scheme_line_id', 'date_from')
    def _check_pay_scheme_period(self):
        for line in self.filtered('pay_scheme_line_id'):
            line.pay_scheme_line_id._check_applies_on(
                line.date_from, what=line.display_name)


class HrVersion(models.Model):
    _inherit = 'hr.version'

    pay_scheme_line_id = fields.Many2one(
        'hr.pay.scheme.line', string='Salary Scheme Position',
        domain=[('kind', '=', 'salary')], tracking=True,
        groups='hr.group_hr_manager',
        help='The position in a scheme of salaries in coefficients (CMU '
             'Resolution No 1078): the wage of this version is filled with '
             'the base value in force on the version date × the coefficient. '
             'A version dated before the scheme applies keeps the tariff-grid '
             'wage.')
    pay_scheme_reduction = fields.Float(
        string='Below Scheme Position, %', digits=(5, 2), tracking=True,
        groups='hr.group_hr_manager', help=REDUCTION_HELP)
    pay_scheme_derived = fields.Selection(
        DERIVED_POSTS, string='Derived Post', tracking=True,
        groups='hr.group_hr_manager', help=DERIVED_HELP)
    pay_scheme_salary = fields.Monetary(
        string='Scheme Salary', currency_field='currency_id',
        compute='_compute_pay_scheme_salary', groups='hr.group_hr_manager',
        help='Base value in force on the version date × coefficient.')

    _pay_scheme_reduction_range = models.Constraint(
        'CHECK(pay_scheme_reduction >= 0 AND pay_scheme_reduction < 100)',
        'The reduction below the scheme position must be from 0 to 100 %.',
    )

    @api.depends('pay_scheme_line_id', 'pay_scheme_reduction', 'date_version')
    def _compute_pay_scheme_salary(self):
        Base = self.env['hr.pay.base.value']
        for version in self:
            scheme = version.pay_scheme_line_id
            value = Base._value_on(version.date_version) if scheme else Base
            ok = value and not (scheme.date_from and version.date_version
                                and version.date_version < scheme.date_from)
            version.pay_scheme_salary = scheme._amount_from(
                value, version.pay_scheme_reduction) if ok else 0.0

    @api.onchange('pay_scheme_line_id', 'pay_scheme_reduction', 'date_version')
    def _onchange_pay_scheme_line_id(self):
        if self.pay_scheme_line_id and self.pay_scheme_salary:
            self.wage = self.pay_scheme_salary

    @api.onchange('pay_scheme_derived')
    def _onchange_pay_scheme_derived(self):
        if self.pay_scheme_derived == 'assistant_educator':
            vals = _derived_defaults(self.env, {
                'pay_scheme_derived': self.pay_scheme_derived})
            self.pay_scheme_line_id = vals.get('pay_scheme_line_id')
            self.pay_scheme_reduction = vals['pay_scheme_reduction']

    @api.constrains('pay_scheme_derived', 'pay_scheme_reduction',
                    'pay_scheme_line_id')
    def _check_pay_scheme_derived(self):
        _check_derived_reduction(self)

    @api.model_create_multi
    def create(self, vals_list):
        SchemeLine = self.env['hr.pay.scheme.line']
        for vals in vals_list:
            _derived_defaults(self.env, vals)
            if vals.get('pay_scheme_line_id') and 'wage' not in vals:
                vals['wage'] = SchemeLine.browse(
                    vals['pay_scheme_line_id'])._amount_on(
                        fields.Date.to_date(vals.get('date_version'))
                        or fields.Date.context_today(self),
                        vals.get('pay_scheme_reduction') or 0.0)
        return super().create(vals_list)

    def write(self, vals):
        vals = _derived_defaults(self.env, dict(vals))
        refill = vals.get('pay_scheme_line_id') or 'pay_scheme_reduction' in vals
        if refill and 'wage' not in vals:
            SchemeLine = self.env['hr.pay.scheme.line']
            for version in self:
                scheme_line = SchemeLine.browse(vals['pay_scheme_line_id']) \
                    if vals.get('pay_scheme_line_id') else version.pay_scheme_line_id
                if not scheme_line:
                    super(HrVersion, version).write(vals)
                    continue
                on_date = fields.Date.to_date(vals.get('date_version')) \
                    or version.date_version
                reduction = vals.get('pay_scheme_reduction', version.pay_scheme_reduction)
                super(HrVersion, version).write(
                    dict(vals, wage=scheme_line._amount_on(on_date, reduction or 0.0)))
            return True
        return super().write(vals)

    @api.constrains('pay_scheme_line_id', 'date_version')
    def _check_pay_scheme_period(self):
        for version in self.filtered('pay_scheme_line_id'):
            version.pay_scheme_line_id._check_applies_on(
                version.date_version,
                what=self.env._('The version of %(employee)s',
                                employee=version.employee_id.name or ''))


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    pay_scheme_line_id = fields.Many2one(
        related='version_id.pay_scheme_line_id', inherited=True,
        readonly=False, groups='hr.group_hr_manager')
    pay_scheme_reduction = fields.Float(
        related='version_id.pay_scheme_reduction', inherited=True,
        readonly=False, groups='hr.group_hr_manager')
    pay_scheme_derived = fields.Selection(
        related='version_id.pay_scheme_derived', inherited=True,
        readonly=False, groups='hr.group_hr_manager')
    pay_scheme_salary = fields.Monetary(
        related='version_id.pay_scheme_salary', inherited=True,
        groups='hr.group_hr_manager')

    @api.onchange('pay_scheme_line_id', 'pay_scheme_reduction', 'date_version')
    def _onchange_pay_scheme_line_id(self):
        if self.pay_scheme_line_id and self.pay_scheme_salary:
            self.wage = self.pay_scheme_salary

    @api.onchange('pay_scheme_derived')
    def _onchange_pay_scheme_derived(self):
        if self.pay_scheme_derived == 'assistant_educator':
            vals = _derived_defaults(self.env, {
                'pay_scheme_derived': self.pay_scheme_derived})
            self.pay_scheme_line_id = vals.get('pay_scheme_line_id')
            self.pay_scheme_reduction = vals['pay_scheme_reduction']
