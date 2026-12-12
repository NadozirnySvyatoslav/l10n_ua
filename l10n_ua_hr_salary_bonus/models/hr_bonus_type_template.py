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
            'accrual_type_id': self.accrual_type_id.id,
            'company_id': company.id,
        }
