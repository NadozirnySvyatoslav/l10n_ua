from odoo import models, fields, api


class HrBonusType(models.Model):
    """Bonus type of a company: its tax settings apply to the bonuses of this
    type in the payslip, and its accrual type tells the period a bonus is for.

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
    is_taxable_pdfo = fields.Boolean(
        string='Taxable (PDFO)',
        default=True,
        help='Include the bonuses of this type in the personal income tax (PDFO) base',
    )
    is_military_tax = fields.Boolean(
        string='Military Tax',
        default=True,
        help='Include the bonuses of this type in the military tax base',
    )
    is_esv_base = fields.Boolean(
        string='ESV Base',
        default=True,
        help='Include the bonuses of this type in the unified social contribution (ESV) base',
    )
    d4_income_type = fields.Char(
        string='4DF Income Type',
        default='101',
        help='Income type code for 4DF tax report',
    )
    accrual_type_id = fields.Many2one(
        'hr.accrual.type',
        string='Accrual Type',
        required=True,
        default=lambda self: self._default_accrual_type(),
        domain=[('category', '=', 'bonus')],
        help='Accrual type of the bonuses of this type in the payslip. Its bonus period (month, '
             'quarter, half-year, year) tells over which months the average salary spreads a bonus.',
    )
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
        return self.env['hr.accrual.type'].search([('code', '=', 'BONUS')], limit=1)

    @api.model
    def _seed_company_types(self, companies=None):
        """Give every company the standard bonus types it does not have yet.

        A type is created from its template when the company has no type with
        that code, archived ones included. Existing types are never changed.
        Called when the module is installed and when a company is created, so
        that a type a company changed or removed stays as the company left it.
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
