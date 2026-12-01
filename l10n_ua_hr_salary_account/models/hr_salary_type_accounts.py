from odoo import fields, models


# Рахунки видів нарахувань і утримань. Жили в l10n_ua_hr_salary, але там
# немає account у depends, тож модуль не встановлювався без бухгалтерії
# (#743, ADR 0016). Колонки й значення ті самі: міграція hr_salary
# 20.0.1.6.0 лише передає поля цьому модулю.
class HrAccrualType(models.Model):
    _inherit = 'hr.accrual.type'

    account_debit_id = fields.Many2one(
        'account.account',
        string='Debit Account',
        help='Expense account'
    )
    account_credit_id = fields.Many2one(
        'account.account',
        string='Credit Account',
        help='Liability account'
    )


class HrDeductionType(models.Model):
    _inherit = 'hr.deduction.type'

    account_debit_id = fields.Many2one(
        'account.account',
        string='Debit Account'
    )
    account_credit_id = fields.Many2one(
        'account.account',
        string='Credit Account'
    )
