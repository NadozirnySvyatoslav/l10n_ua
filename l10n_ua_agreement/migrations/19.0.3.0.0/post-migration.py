"""19.0.3.0.0: шаблон за замовчуванням для стандартних типів договорів.

Типи договорів — noupdate-записи, тож поле template_id, додане у цій версії,
оновлення модуля їм не заповнить. Заповнюємо лише порожні.
"""
from odoo import SUPERUSER_ID, api

LINKS = {
    'agreement_type_services': 'template_services',
    'agreement_type_support': 'template_services',
    'agreement_type_supply': 'template_supply',
    'agreement_type_contract': 'template_works',
    'agreement_type_purchase': 'template_purchase_supply',
}


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for type_xmlid, template_xmlid in LINKS.items():
        atype = env.ref(f'l10n_ua_agreement.{type_xmlid}', raise_if_not_found=False)
        template = env.ref(f'l10n_ua_agreement.{template_xmlid}', raise_if_not_found=False)
        if atype and template and not atype.template_id:
            atype.template_id = template
