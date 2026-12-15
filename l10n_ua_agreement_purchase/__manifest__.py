{
    'name': 'Ukraine - Agreements in Purchases (Договори в закупівлях)',
    'version': '19.0.1.0.0',
    'category': 'Inventory/Purchase',
    'summary': 'Vendor agreement on purchase orders, carried over to vendor bills',
    'description': """
Договори в закупівлях
=====================

Місток між ``l10n_ua_agreement`` і ``purchase``:

* поле «Договір» у замовленні постачальнику — лише договори з цим
  постачальником, з напрямом «закупівля», на підписанні або підписані;
* договір переходить у рахунок постачальника, створений із замовлення
  (коли встановлено ``l10n_ua_agreement_account``);
* кнопка «Закупівлі» на договорі, пошук замовлень за договором.
    """,
    'author': 'Svyatoslav Nadozirny',
    'website': 'https://1c-to-odoo.many2one.online',
    'license': 'LGPL-3',
    'depends': [
        'purchase',
        'l10n_ua_agreement',
    ],
    'data': [
        'views/purchase_order_views.xml',
        'views/agreement_views.xml',
    ],
    'demo': [
        'demo/agreement_purchase_demo.xml',
    ],
    'installable': True,
    'auto_install': True,
}
