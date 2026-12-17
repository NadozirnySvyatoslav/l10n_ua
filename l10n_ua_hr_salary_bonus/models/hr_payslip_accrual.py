from odoo import models, fields, api


class HrPayslipAccrual(models.Model):
    _inherit = 'hr.payslip.accrual'

    bonus_id = fields.Many2one(
        'hr.bonus',
        string='Bonus',
        readonly=True,
        index='btree_not_null',
        ondelete='set null',
        help='Bonus paid by this line. The line is created by the payslip computation and follows '
             'the bonus: its tax settings are those of the bonus type.',
    )

    @api.depends(
        'accrual_type_id.is_taxable_pdfo', 'accrual_type_id.is_military_tax',
        'accrual_type_id.is_esv_base', 'accrual_type_id.d4_income_type',
        'bonus_id.bonus_type_id.is_taxable_pdfo', 'bonus_id.bonus_type_id.is_military_tax',
        'bonus_id.bonus_type_id.is_esv_base', 'bonus_id.bonus_type_id.d4_income_type',
    )
    def _compute_tax_settings(self):
        super()._compute_tax_settings()
        for line in self.filtered('bonus_id'):
            bonus_type = line.bonus_id.bonus_type_id
            line.is_taxable_pdfo = bonus_type.is_taxable_pdfo
            line.is_military_tax = bonus_type.is_military_tax
            line.is_esv_base = bonus_type.is_esv_base
            line.d4_income_type = bonus_type.d4_income_type
