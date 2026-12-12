from odoo import api, models


class HrPayslipAccrual(models.Model):
    _inherit = 'hr.payslip.accrual'

    @api.model
    def _selection_source_ref(self):
        # A bonus line refers to the bonus it pays, so the bonus is paid once.
        return super()._selection_source_ref() + [('hr.bonus', self.env._('Bonus'))]
