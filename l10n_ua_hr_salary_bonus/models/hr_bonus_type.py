from odoo import api, fields, models


class HrBonusType(models.Model):
    """Bonus type of a company: its accrual type is the one of the payslip
    line of its bonuses, and the taxes follow that accrual type.

    Every company has bonus types of its own, created from the standard ones
    (`hr.bonus.type.template`) when the module is installed or the company is
    created; a change in one company does not affect the others.
    """
    _name = 'hr.bonus.type'
    _description = 'Bonus Type'
    _order = 'sequence, name'

    name = fields.Char(
        string='Name',
        required=True,
        translate=True,
    )
    code = fields.Char(
        string='Code',
        required=True,
    )
    sequence = fields.Integer(
        string='Sequence',
        default=10,
    )
    accrual_type_id = fields.Many2one(
        'hr.accrual.type',
        string='Accrual Type',
        required=True,
        default=lambda self: self._default_accrual_type(),
        domain=[('category', '=', 'bonus')],
        help='Accrual type of the payslip line of the bonuses of this type. '
             'The taxes of the line are set in the accrual type.',
    )
    # The tax settings belong to the accrual type; shown here to read only.
    is_taxable_pdfo = fields.Boolean(related='accrual_type_id.is_taxable_pdfo')
    is_military_tax = fields.Boolean(related='accrual_type_id.is_military_tax')
    is_esv_base = fields.Boolean(related='accrual_type_id.is_esv_base')
    d4_income_type = fields.Char(related='accrual_type_id.d4_income_type')
    active = fields.Boolean(
        string='Active',
        default=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        default=lambda self: self.env.company,
    )

    _code_uniq = models.Constraint(
        'UNIQUE(code, company_id)',
        'Bonus type code must be unique per company!',
    )

    @api.model
    def _default_accrual_type(self):
        return self.env.ref('l10n_ua_hr_salary.accrual_type_bonus', raise_if_not_found=False)

    @api.model
    def _seed_company_types(self, companies=None):
        """Give every company the standard bonus types it does not have yet.

        A type is created from its template when the company has no type with
        that code, archived ones included. Existing types are never changed.
        Called when the module is installed or updated and when a company is
        created, so that a type a company changed, archived or recoded stays
        as the company left it.
        """
        Types = self.sudo().with_context(active_test=False)
        if companies is None:
            companies = self.env['res.company'].sudo().search([])
        templates = self.env['hr.bonus.type.template'].sudo().search([])
        existing = {
            (bonus_type.company_id.id, bonus_type.code)
            for bonus_type in Types.search([('company_id', 'in', companies.ids)])
        }
        pairs = [
            (template, company)
            for company in companies
            for template in templates
            if (company.id, template.code) not in existing
        ]
        created = Types.create([template._company_values(company) for template, company in pairs])
        for (template, _company), bonus_type in zip(pairs, created):
            translations = {
                translation['lang']: translation['value']
                for translation in template.get_field_translations('name')[0]
                if translation['value']
            }
            if translations:
                bonus_type.update_field_translations('name', translations)
        return created
