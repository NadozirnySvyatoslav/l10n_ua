{
    'name': 'Україна — Елеватор: приймання, доробка і вартість партій зерна',
    'version': '19.0.1.0.1',
    'category': 'Inventory/Localization',
    'summary': 'Приймання зерна від постачальників з вагами й лабораторією, '
               'очищення, сушіння, усушка, тарифи елеватора у вартості партії, '
               'рік урожаю, змішаний силос з пропорційним списанням',
    'description': """
Елеватор для переробного підприємства
=====================================

* Приймання зерна від постачальника за замовленням на закупівлю:
  брутто/тара/нетто, вологість, смітна домішка, клас, рік урожаю,
  лабораторний статус партії.
* Тарифи елеватора (доставка, приймання, аналіз, очищення, сушіння,
  зберігання, відвантаження у виробництво) з базою: тонна фізичної ваги,
  тонно-відсоток знятої вологи, тонна-місяць.
* Витрати елеватора потрапляють у вартість конкретної партії (оцінка по
  партіях Odoo 19, AVCO).
* Доробка: очищення з оприбуткуванням зворотних відходів за умовною
  вартістю (зменшують вартість зерна), сушіння з розрахунком усушки,
  вартість партії до і після кожного кроку.
* Щомісячне нарахування зберігання на залишки партій.
* Стратегія відбору «Пропорційно»: зі змішаного силосу всі урожаї
  списуються пропорційно залишкам.
* Статус якості партії: до схвалення лабораторією партію не можна
  зарезервувати, відвантажити чи передати у виробництво.
* Ринкові ціни сировини для управлінської (економічної) оцінки.
    """,
    'author': 'Svyatoslav Nadozirny',
    'website': 'https://1c-to-odoo.many2one.online',
    'license': 'LGPL-3',
    'depends': [
        'purchase_stock',
        'stock_account',
    ],
    'data': [
        'security/elevator_security.xml',
        'security/ir.model.access.csv',
        'security/multicompany_security.xml',
        'data/elevator_data.xml',
        'views/elevator_tariff_views.xml',
        'views/elevator_cost_views.xml',
        'views/elevator_receipt_views.xml',
        'views/elevator_processing_views.xml',
        'views/elevator_storage_views.xml',
        'views/market_price_views.xml',
        'views/stock_lot_views.xml',
        'views/product_views.xml',
        'views/res_config_settings_views.xml',
        'wizard/harvest_year_report_views.xml',
        'views/menu_views.xml',
    ],
    'installable': True,
    'application': True,
    'auto_install': False,
    'price': 0,
    'currency': 'EUR',
}
