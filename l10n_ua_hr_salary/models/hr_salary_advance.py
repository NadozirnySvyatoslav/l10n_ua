from odoo import models, fields, api, _
from odoo.exceptions import UserError
from odoo.tools import format_date


class HrSalaryAdvance(models.Model):
    _name = 'hr.salary.advance'
    _description = 'Salary Advance'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(
        string='Reference', required=True, copy=False,
        readonly=True, default=lambda self: _('New'),
    )
    employee_id = fields.Many2one(
        'hr.employee', string='Employee', required=True,
        tracking=True, index=True,
    )
    date = fields.Date(
        string='Payment Date', required=True,
        default=fields.Date.context_today, tracking=True,
    )
    wage_percent = fields.Float(
        string='Wage Percentage', 
        default=50.0, 
        tracking=True,
    )
    calculation_method = fields.Selection([
        ('percent', 'Wage Percentage'),
        ('worked_days', 'Based on Actual Days Worked'),
    ], string='Calculation Method', default='percent', required=True,
        tracking=True,
        help='Wage Percentage: the percentage of the wage. Based on Actual '
             'Days Worked: the hours of the timesheet from the 1st of the '
             'month to the payment date, at the hourly rate of the employee.')
    worked_hours = fields.Float(
        string='Hours Worked', readonly=True, copy=False,
        help='Hours of the timesheet from the 1st of the month to the payment '
             'date, as the advance batch read them.')
    norm_hours = fields.Float(
        string='Norm Hours of the Month', readonly=True, copy=False,
        help='The working time norm of the month the hourly rate of a salary '
             'is taken over.')
    hourly_rate = fields.Float(
        string='Hourly Rate', readonly=True, copy=False, digits=(16, 4),
        help='The rate an hour worked is paid at: the salary over the norm of '
             'the month, or the hourly rate of the tariff grade.')
    gross_amount = fields.Monetary(
        string='Gross',
        compute='_compute_gross_amount', store=True,
        currency_field='currency_id',
    )
    pdfo_rate = fields.Float(
        string='PDFO (%)', compute='_compute_tax_rates', store=True,
        readonly=False, precompute=True,
        help='Rate of the payroll parameters of the advance company on the '
             'payment date. Can be corrected by hand.')
    pdfo_amount = fields.Monetary(
        string='PDFO',
        compute='_compute_taxes', store=True,
        currency_field='currency_id',
    )
    military_rate = fields.Float(
        string='Military Tax (%)', compute='_compute_tax_rates', store=True,
        readonly=False, precompute=True,
        help='Rate of the payroll parameters of the advance company on the '
             'payment date. Can be corrected by hand.')
    military_amount = fields.Monetary(
        string='Military Tax',
        compute='_compute_taxes', store=True,
        currency_field='currency_id',
    )
    amount = fields.Monetary(
        string='Net Advance',
        compute='_compute_taxes', store=True, tracking=True,
        currency_field='currency_id',
    )
    currency_id = fields.Many2one(
        'res.currency', related='company_id.currency_id',
        store=True, readonly=True,
    )
    state = fields.Selection([
        ('draft', 'Draft'),
        ('confirmed', 'Confirmed'),
        ('paid', 'Paid'),
    ], string='Status', default='draft', required=True,
        tracking=True, index=True,
    )
    notes = fields.Text(string='Notes')
    advance_run_id = fields.Many2one(
        'hr.salary.advance.run', string='Advance Batch',
        readonly=True, copy=False, ondelete='set null',
    )
    payslip_id = fields.Many2one(
        'hr.payslip', string='Payslip', readonly=True, copy=False,
        help='Payslip from which this advance was deducted',
    )
    company_id = fields.Many2one(
        'res.company', string='Company', required=True,
        default=lambda self: self.env.company,
    )
    department_id = fields.Many2one(
        'hr.department', related='employee_id.department_id',
        store=True, readonly=True,
    )

    # `staffing_line_id.salary` is no longer a dependency: the field is
    # computed and not stored, so the ORM has no column to walk the path back
    # through. The fallback in the method body stays; only the moment of
    # recomputation changes - draft advances are refreshed when the run
    # regenerates them, and confirmed ones must not change retroactively.
    @api.depends(
        'employee_id', 'wage_percent', 'date',
        'calculation_method', 'worked_hours', 'hourly_rate',
        'employee_id.current_version_id.wage',
        'employee_id.current_version_id.salary_currency_id',
    )
    def _compute_gross_amount(self):
        for advance in self:
            if advance.calculation_method == 'worked_days':
                # The hours and the rate are the batch's snapshot of the
                # timesheet: a confirmed advance must not follow a sheet that
                # is reopened later.
                advance.gross_amount = round(
                    advance.hourly_rate * advance.worked_hours, 2)
                continue
            wage = 0.0
            if advance.employee_id:
                version = advance.employee_id.current_version_id
                if version:
                    # Курс — на дату виплати авансу: аванс середини місяця й
                    # зарплата в кінці рахуються кожне за своїм. За тією ж
                    # датою питається і штатний розпис, коли на версії окладу
                    # немає.
                    #
                    # Ворота `wage_from_staffing` — з компанії авансу. Там, де
                    # компанія вимкнула фолбек, листок рахує нуль; аванс зі
                    # штатного розпису лишив би той листок утримувати аванс,
                    # якого він не нарахував.
                    wage = version._l10n_ua_effective_wage(
                        advance.date,
                        company=advance.company_id or version.company_id)
            advance.gross_amount = round(wage * advance.wage_percent / 100, 2)

    @api.depends('company_id', 'date')
    def _compute_tax_rates(self):
        """Rates of the company's payroll parameters on the payment date.

        The advance withholds the same taxes as the payslip, so it reads the
        rates where the payslip reads them, instead of keeping statutory
        numbers of its own. A confirmed advance keeps the rates it was
        computed with; without parameters the rates stay at zero, and
        `action_confirm` refuses such an advance.
        """
        Params = self.env['hr.psp.parameters']
        for advance in self:
            if advance.state != 'draft':
                continue
            params = Params.get_parameters(advance.date, advance.company_id.id) \
                if advance.date and advance.company_id else None
            advance.pdfo_rate = params.pdfo_rate if params else 0.0
            advance.military_rate = params.military_tax_rate if params else 0.0

    @api.depends(
        'gross_amount', 'pdfo_rate', 'military_rate',
        'employee_id.current_version_id.contract_type_ua',
        'employee_id.current_version_id.diia_city_employee',
    )
    def _compute_taxes(self):
        for advance in self:
            pdfo_rate = advance.pdfo_rate
            military_rate = advance.military_rate

            if advance.employee_id:
                version = advance.employee_id.current_version_id
                if version:
                    is_gig = (
                        version.contract_type_ua == 'gig'
                        or version.diia_city_employee
                    )
                    if is_gig:
                        pdfo_rate = 5.0

            pdfo = round(advance.gross_amount * pdfo_rate / 100, 2)
            military = round(advance.gross_amount * military_rate / 100, 2)
            advance.pdfo_amount = pdfo
            advance.military_amount = military
            advance.amount = advance.gross_amount - pdfo - military

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('hr.salary.advance') or _('New')
        return super().create(vals_list)

    def action_confirm(self):
        Params = self.env['hr.psp.parameters']
        for advance in self:
            if advance.state != 'draft':
                raise UserError(_('Only draft advances can be confirmed.'))
            if not Params.get_parameters(advance.date, advance.company_id.id):
                # Otherwise the advance would withhold taxes at rates nobody
                # has set for this company.
                raise UserError(_(
                    'No payroll parameters are defined for company '
                    '"%(company)s" on %(date)s. Add them in Payroll → '
                    'Configuration → PSP Parameters before confirming the '
                    'advance.',
                    company=advance.company_id.display_name,
                    date=format_date(self.env, advance.date)))
        self.write({'state': 'confirmed'})

    def action_draft(self):
        for advance in self:
            if advance.state == 'paid':
                raise UserError(_('Paid advances cannot be reset to draft.'))
        self.write({'state': 'draft', 'payslip_id': False})

    def unlink(self):
        for advance in self:
            if advance.state == 'paid':
                raise UserError(_('Cannot delete paid advances.'))
        return super().unlink()

