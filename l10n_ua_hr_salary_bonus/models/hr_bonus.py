import calendar

from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError

# States of a payslip whose lines can still change
OPEN_PAYSLIP_STATES = ('draft', 'verify')


class HrBonus(models.Model):
    _name = 'hr.bonus'
    _description = 'Employee Bonus'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(
        string='Reference',
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('New'),
    )
    employee_id = fields.Many2one(
        'hr.employee',
        string='Employee',
        required=True,
        tracking=True,
        index=True,
    )
    bonus_type_id = fields.Many2one(
        'hr.bonus.type',
        string='Bonus Type',
        required=True,
        tracking=True,
        check_company=True,
    )
    accrual_type_id = fields.Many2one(
        'hr.accrual.type',
        string='Accrual Type',
        compute='_compute_accrual_type_id',
        store=True,
        readonly=False,
        precompute=True,
        tracking=True,
        domain=[('category', '=', 'bonus')],
        help='Accrual type of the bonus in the payslip, by default the one of its bonus type. A bonus for '
             'a quarter, half-year or year is spread by the average salary over the months it is for.',
    )
    accrual_bonus_months = fields.Selection(
        related='accrual_type_id.l10n_ua_bonus_months',
    )
    period_to = fields.Date(
        string='For Period Ending',
        tracking=True,
        help='For a bonus for a quarter, half-year or year: a day of the last month of the period it is '
             'for, when that is not the month of the bonus (a bonus for the first quarter paid in April: '
             'March). Empty means the month of the bonus.',
    )
    date = fields.Date(
        string='Date',
        required=True,
        default=fields.Date.context_today,
        tracking=True,
    )
    amount = fields.Monetary(
        string='Amount',
        required=True,
        tracking=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        related='company_id.currency_id',
        store=True,
        readonly=True,
    )
    state = fields.Selection([
        ('draft', 'Draft'),
        ('confirmed', 'Confirmed'),
        ('paid', 'Paid'),
    ], string='Status',
        default='draft',
        required=True,
        tracking=True,
        index=True,
    )
    notes = fields.Text(
        string='Notes',
    )
    payslip_id = fields.Many2one(
        'hr.payslip',
        string='Payslip',
        readonly=True,
        copy=False,
        help='Payslip that includes this bonus',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        default=lambda self: self.env.company,
    )
    department_id = fields.Many2one(
        'hr.department',
        string='Department',
        related='employee_id.department_id',
        store=True,
        readonly=True,
    )

    @api.depends('bonus_type_id')
    def _compute_accrual_type_id(self):
        for bonus in self:
            bonus.accrual_type_id = bonus.bonus_type_id.accrual_type_id

    @api.constrains('period_to', 'date', 'accrual_type_id')
    def _check_period_to(self):
        for bonus in self.filtered('period_to'):
            if (bonus.accrual_bonus_months or '1') == '1':
                raise ValidationError(_(
                    'The period ending is only for a bonus for a quarter, half-year or year: '
                    'choose such an accrual type for %s.', bonus.name,
                ))
            month_end = bonus.date.replace(day=calendar.monthrange(bonus.date.year, bonus.date.month)[1])
            if bonus.period_to > month_end:
                raise ValidationError(_(
                    'The period of the bonus %s cannot end after the month of the bonus.', bonus.name,
                ))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('hr.bonus') or _('New')
        return super().create(vals_list)

    @api.onchange('company_id')
    def _onchange_company_id(self):
        if self.employee_id and self.employee_id.company_id \
                and self.employee_id.company_id != self.company_id:
            self.employee_id = False

    def action_confirm(self):
        """Confirm the bonus - makes it ready for payroll inclusion."""
        for bonus in self:
            if bonus.state != 'draft':
                raise UserError(_('Only draft bonuses can be confirmed.'))
            if not bonus.employee_id.bonus_system_enabled:
                raise UserError(_(
                    'Bonus system is not enabled for employee %s. '
                    'Enable it in employee settings first.'
                ) % bonus.employee_id.name)
        self.write({'state': 'confirmed'})

    def action_draft(self):
        """Reset bonus to draft state."""
        for bonus in self:
            if bonus.state == 'paid':
                raise UserError(_('Paid bonuses cannot be reset to draft.'))
        self._release_from_payslips()
        self.write({'state': 'draft'})

    def action_cancel(self):
        """Cancel the bonus (back to draft)."""
        self.action_draft()

    def unlink(self):
        for bonus in self:
            if bonus.state == 'paid':
                raise UserError(_('Cannot delete paid bonuses.'))
        self._release_from_payslips()
        return super().unlink()

    def _release_from_payslips(self):
        """Take the bonuses out of their payslips: their lines go from the
        payslips that can still change. A payslip already done keeps its
        lines, so the bonus cannot leave it."""
        lines = self.env['hr.payslip.accrual'].search([('bonus_id', 'in', self.ids)])
        closed = (lines.payslip_id | self.payslip_id).filtered(
            lambda payslip: payslip.state not in OPEN_PAYSLIP_STATES + ('cancel',))
        if closed:
            raise UserError(_(
                'The payslip %s that includes this bonus is done: reset the payslip to draft first.',
                closed[0].display_name,
            ))
        lines.filtered(lambda line: line.payslip_id.state in OPEN_PAYSLIP_STATES).unlink()
        self.filtered('payslip_id').write({'payslip_id': False})
