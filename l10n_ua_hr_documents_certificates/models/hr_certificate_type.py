from odoo import models, fields, api, _
from odoo.exceptions import AccessError, ValidationError

from ..tools.safe_template import UnsafeTemplateError, check_template

# template_body is rendered server-side with QWeb (hr.certificate
# ._render_template), and QWeb expressions are Python. Whoever can edit it can
# run code on the server, so only system administrators may change it. The
# rest of the certificate type (name, code, sequence) stays with HR managers.
PROTECTED_TEMPLATE_FIELDS = ('template_body',)

# On top of that, template_body is checked against a whitelist before it is
# saved or rendered (tools/safe_template.py). Functions from
# hr.certificate._get_render_context a template may call:
TEMPLATE_CALLS = frozenset({
    'format_date', 'format_date_long', 'format_money', 'format_days',
    'amount_to_words', 'len',
})
TEMPLATE_METHODS = frozenset()


def _check_template_editor(env, field_names):
    if env.su or not set(field_names) & set(PROTECTED_TEMPLATE_FIELDS):
        return
    if not env.user.has_group('base.group_system'):
        raise AccessError(_(
            "Only system administrators can edit certificate templates: "
            "their text is rendered on the server."
        ))


class HrCertificateType(models.Model):
    _name = 'hr.certificate.type'
    _description = 'HR Certificate Type'
    _order = 'sequence, name'

    name = fields.Char(
        string='Name',
        required=True,
        translate=True
    )
    code = fields.Char(
        string='Code',
        required=True
    )
    sequence = fields.Integer(
        string='Sequence',
        default=10
    )
    description = fields.Text(
        string='Description',
        translate=True
    )

    # Sequence for numbering
    sequence_id = fields.Many2one(
        'ir.sequence',
        string='Document Sequence',
        help='Sequence used for numbering certificates of this type'
    )

    # Template settings
    template_body = fields.Html(
        string='Template Body',
        translate=True,
        sanitize=False,
        help="""Available placeholders:
        {company_name} - Company name
        {company_director} - Company director name
        {company_director_position} - Director position
        {company_address} - Company address
        {company_edrpou} - Company EDRPOU code
        {company_phone} - Company phone
        {employee_name} - Employee full name
        {employee_name_genitive} - Employee name in genitive case
        {employee_position} - Employee job position
        {employee_department} - Employee department
        {employee_hire_date} - Hire date
        {employee_rnokpp} - Employee RNOKPP (Tax ID)
        {employee_passport} - Employee passport
        {salary_amount} - Current salary
        {salary_words} - Salary in words
        {work_experience} - Work experience at company
        {certificate_number} - Certificate number
        {certificate_date} - Certificate issue date
        {certificate_date_words} - Issue date in words
        {destination} - Certificate destination (за місцем вимоги)
        {period_from} - Period start (for salary certificates)
        {period_to} - Period end (for salary certificates)
        {total_income} - Total income for period
        {total_income_words} - Total income in words
        {current_date} - Current date
        """
    )

    # Certificate settings
    requires_salary_info = fields.Boolean(
        string='Requires Salary Information',
        help='If checked, salary data will be included'
    )
    requires_period = fields.Boolean(
        string='Requires Period',
        help='If checked, period dates are required'
    )
    requires_destination = fields.Boolean(
        string='Requires Destination',
        default=True,
        help='If checked, destination field is required'
    )
    validity_days = fields.Integer(
        string='Validity (days)',
        default=30,
        help='Number of days the certificate is valid'
    )

    # Report template
    report_id = fields.Many2one(
        'ir.actions.report',
        string='Report Template',
        domain="[('model', '=', 'hr.certificate')]",
        help='Custom report template for this certificate type'
    )

    active = fields.Boolean(
        string='Active',
        default=True
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        default=lambda self: self.env.company
    )

    # Statistics
    certificates_count = fields.Integer(
        string='Certificates Count',
        compute='_compute_certificates_count'
    )

    _unique_code_company = models.Constraint(
        'UNIQUE(code, company_id)',
        'Certificate type code must be unique per company!',
    )

    def _compute_certificates_count(self):
        for record in self:
            record.certificates_count = self.env['hr.certificate'].search_count([
                ('certificate_type_id', '=', record.id)
            ])

    @api.model_create_multi
    def create(self, vals_list):
        """Create sequence for new certificate type if not provided"""
        for vals in vals_list:
            _check_template_editor(self.env, vals)
        records = super().create(vals_list)
        for record in records:
            if not record.sequence_id:
                record._create_sequence()
        return records

    def write(self, vals):
        _check_template_editor(self.env, vals)
        return super().write(vals)

    @api.constrains('template_body')
    def _check_template_expressions(self):
        """Refuse to save a template the certificate would refuse to render."""
        for record in self:
            if not record.template_body:
                continue
            try:
                check_template(record.template_body, TEMPLATE_CALLS, TEMPLATE_METHODS)
            except UnsafeTemplateError as e:
                raise ValidationError(_(
                    "Certificate template %(name)s contains an expression that "
                    "is not allowed: %(error)s", name=record.name, error=e)) from e

    def update_field_translations(self, field_name, translations, *args, **kwargs):
        _check_template_editor(self.env, [field_name])
        return super().update_field_translations(field_name, translations, *args, **kwargs)

    def _create_sequence(self):
        """Create a sequence for this certificate type"""
        self.ensure_one()
        sequence_vals = {
            'name': f'HR Certificate: {self.name}',
            'code': f'hr.certificate.{self.code}',
            'prefix': f'Д-{self.code.upper()}-%(year)s/',
            'padding': 4,
            'company_id': self.company_id.id if self.company_id else False,
        }
        sequence = self.env['ir.sequence'].create(sequence_vals)
        self.sequence_id = sequence.id

    def action_view_certificates(self):
        """View certificates of this type"""
        self.ensure_one()
        return {
            'name': self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'hr.certificate',
            'view_mode': 'list,form',
            'domain': [('certificate_type_id', '=', self.id)],
            'context': {'default_certificate_type_id': self.id},
        }
