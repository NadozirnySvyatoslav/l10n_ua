from odoo import models, fields


class HrBonusTypeTemplate(models.Model):
    """Standard bonus types shipped with the module.

    A reference loaded from data/hr_bonus_type_template_data.xml. It belongs to
    no company and is never used in a payslip: every company gets its own
    `hr.bonus.type` records created from it, and from then on the company's
    administrator manages them independently.
    """
    _name = 'hr.bonus.type.template'
    _description = 'Standard Bonus Type'
    _order = 'sequence, id'

    name = fields.Char(string='Name', required=True, translate=True)
    code = fields.Char(string='Code', required=True)
    sequence = fields.Integer(string='Sequence', default=10)
    is_taxable_pdfo = fields.Boolean(string='Taxable (PDFO)', default=True)
    is_military_tax = fields.Boolean(string='Military Tax', default=True)
    is_esv_base = fields.Boolean(string='ESV Base', default=True)
    d4_income_type = fields.Char(string='4DF Income Type', default='101')
    accrual_type_id = fields.Many2one(
        'hr.accrual.type', string='Accrual Type', required=True,
        domain=[('category', '=', 'bonus')],
    )

    _code_uniq = models.Constraint(
        'UNIQUE(code)',
        'A standard bonus type with this code already exists.',
    )

    def _company_values(self, company):
        self.ensure_one()
        return {
            'name': self.name,
            'code': self.code,
            'sequence': self.sequence,
            'is_taxable_pdfo': self.is_taxable_pdfo,
            'is_military_tax': self.is_military_tax,
            'is_esv_base': self.is_esv_base,
            'd4_income_type': self.d4_income_type,
            'accrual_type_id': self.accrual_type_id.id,
            'company_id': company.id,
        }
