{
    'name': 'Ukraine - HR Salary Bonus',
    'version': '19.0.1.1.0',
    'category': 'Human Resources/Payroll',
    'summary': 'Bonus management for Ukrainian payroll',
    'description': """
Ukraine - HR Salary Bonus
=========================

This module adds bonus management functionality to Ukrainian payroll:

* Bonus types of each company with tax settings (PDFO, Military Tax, ESV,
  4DF income type) and the accrual type of their bonuses; every company gets
  the standard types when the module is installed or the company is created,
  and manages them independently
* Bonus records linked to employees, with the period a bonus for a quarter,
  half-year or year is for (used by the average salary)
* Integration with payslip calculation: one line per bonus, taxed by the
  settings of its bonus type
* Workflow: Draft → Confirmed → Paid

Bonuses are automatically included in salary calculation when:
- Employee has bonus system enabled
- Bonus is in 'confirmed' state
- Bonus date falls within payslip period
- Bonus is not in another payslip
    """,
    'author': 'NDEV',
    'website': 'https://1c-to-odoo.many2one.online',
    'license': 'LGPL-3',
    'depends': [
        'l10n_ua_hr_salary',
    ],
    'data': [
        'security/ir.model.access.csv',
        'security/multicompany_security.xml',
        'data/ir_sequence_data.xml',
        'data/hr_bonus_type_template_data.xml',
        'views/hr_bonus_type_views.xml',
        'views/hr_bonus_views.xml',
        'views/hr_employee_views.xml',
        'views/hr_payslip_views.xml',
        'views/menu_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
