{
    'name': 'Ukraine - Agreements (Договори)',
    'version': '19.0.3.0.1',
    'category': 'Sales/Localization',
    'summary': 'Agreement management: registration journals, templates and clause '
               'library, approval route, КЕП signature, obligations, renewal and termination',
    'description': """
Ukraine Agreements (Договори)
=============================

Облік договорів з покупцями та постачальниками, без залежностей від OCA:

* Договір як окремий документ: номер із журналу реєстрації (спільного або
  окремого для типу договору), дата реєстрації, тип, сторона (покупець /
  постачальник), сума, умови оплати, строк дії, відповідальний, теги, історія;
* Шаблони договорів (як шаблони кадрових наказів): шапка з преамбулою,
  пронумеровані розділи з бібліотеки типових умов (предмет, ціна і розрахунки,
  поставка / приймання, якість, відповідальність, форс-мажор, конфіденційність,
  антикорупційне застереження, спори, строк дії, прикінцеві положення) і
  реквізити сторін; текст генерується з даних договору і друкується;
* Тип договору: журнал реєстрації, шаблон, строк дії, автопролонгація,
  маршрут погодження (візування) з порогом суми;
* Життєвий цикл: Чернетка → Погодження → На підписанні → Діючий →
  Завершений (автоматично після дати завершення або продовжений при
  автопролонгації) / Розірваний (з причиною та датою) / Скасований;
* Погодження за маршрутом: послідовні й паралельні кроки, активності
  погоджувачам, відхилення з коментарем повертає договір у чернетку;
* Зобов'язання за договором (оплата, поставка, етапи, документи): графік,
  прострочення, нагадування відповідальним; нагадування про закінчення строку;
* Підпис нашої сторони КЕП у браузері (``l10n_ua_sign``): підписаний файл
  ``.p7s`` зберігається в договорі; документ, підписаний обома сторонами, —
  окремим вкладенням;
* Додаткові угоди як дочірні договори, з власним шаблоном;
* Друкована форма договору та акта наданих послуг;
* Договір у замовленні на продаж, лічильник договорів у контрагента.

Взаєморозрахунки в розрізі договорів — ``l10n_ua_agreement_account``;
періодичні рахунки — ``l10n_ua_agreement_recurring``.
    """,
    'author': 'Svyatoslav Nadozirny',
    'website': 'https://1c-to-odoo.many2one.online',
    'license': 'LGPL-3',
    'depends': [
        'sale',
        'l10n_ua_sign',
    ],
    'data': [
        'security/ir.model.access.csv',
        'security/l10n_ua_agreement_security.xml',
        'data/ir_sequence_data.xml',
        'data/mail_activity_data.xml',
        'data/agreement_type_data.xml',
        'data/agreement_clause_data.xml',
        'data/agreement_template_data.xml',
        'data/agreement_termination_reason_data.xml',
        'report/agreement_report.xml',
        'report/agreement_report_templates.xml',
        'views/agreement_config_views.xml',
        'views/agreement_views.xml',
        'views/sale_partner_views.xml',
        'data/ir_cron_data.xml',
    ],
    'demo': [
        'demo/agreement_demo.xml',
    ],
    'installable': True,
    'application': True,
    'auto_install': False,
}
