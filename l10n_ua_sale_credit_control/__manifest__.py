{
    'name': 'Україна — Кредитний контроль продажів і дебіторська заборгованість',
    'version': '19.0.1.0.0',
    'category': 'Sales/Localization',
    'summary': 'Групи клієнтів, кредитні ліміти і прострочка: блокування '
               'замовлення та відвантаження, розблокування з погодженням і '
               'журналом рішень, дебіторка за термінами, прогноз надходжень, '
               'нагадування, резерв сумнівних боргів',
    'description': """
Кредитний контроль
==================

* Групи клієнтів (зовнішні, підприємства холдингу): умови оплати,
  кредитний ліміт і допустима прострочка за замовчуванням.
* Перед підтвердженням замовлення і перед відвантаженням система
  перевіряє прострочену заборгованість, кредитний ліміт (з урахуванням
  відкритих замовлень) і передоплату — і блокує операцію.
* Розблокування — лише за погодженим дозволом: хто просив, хто
  погодив, коли, на яку суму, з якою причиною і до якої дати; усе в
  історії замовлення і клієнта.
* Дебіторська заборгованість за термінами (поточна, 1–30, 31–60, понад
  60 днів) з переходом до документа; окремо — підприємства холдингу.
* Прогноз надходжень коштів за датами оплати.
* Нагадування боржникам електронною поштою.
* Резерв сумнівних боргів за відсотками до груп прострочки (проводка).
    """,
    'author': 'Svyatoslav Nadozirny',
    'website': 'https://1c-to-odoo.many2one.online',
    'license': 'LGPL-3',
    'depends': [
        'sale_stock',
        'account',
    ],
    'data': [
        'security/credit_security.xml',
        'security/ir.model.access.csv',
        'security/multicompany_security.xml',
        'data/credit_data.xml',
        'views/customer_group_views.xml',
        'views/credit_release_views.xml',
        'views/res_partner_views.xml',
        'views/sale_order_views.xml',
        'views/stock_picking_views.xml',
        'report/receivable_aging_views.xml',
        'wizard/doubtful_reserve_views.xml',
        'views/menu_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
    'price': 0,
    'currency': 'EUR',
}
