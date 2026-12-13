"""Додаток 1 (ЄСВ) — тепер окрема галочка; ЄСВ рахується лише з нею.

Декларації з кабінету — за ознакою HD1 / пов'язаним документом F0133109 поданого
XML; решта — без додатка (раніше ЄСВ додавався до кожної декларації, а XML його
не містив).

Суми ЄСВ і «Всього до сплати» перераховуються лише в чернетках і розрахованих
деклараціях. У поданих і прийнятих суми лишаються такими, як їх подано, —
змінюється тільки ознака додатка.
"""
from odoo import SUPERUSER_ID, api

AMOUNT_FIELDS = ('esv_base', 'esv_amount', 'total_payable')
LOCKED_STATES = ('submitted', 'accepted')


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Declaration = env['l10n_ua.fop.declaration'].with_context(l10n_ua_fop_declaration_unlock=True)
    declarations = Declaration.search([])
    locked = declarations.filtered(lambda d: d.state in LOCKED_STATES)
    amount_fields = [Declaration._fields[fname] for fname in AMOUNT_FIELDS]
    # Захищаємо всі поля спільного обчислення (_compute_taxes): інакше перерахунок
    # ЄП чи ВЗ поданої декларації переписав би й ЄСВ та «до сплати».
    protected = {f for field in amount_fields
                 for f in Declaration.pool.field_computed.get(field, [field])}
    with env.protecting(protected, locked):
        for decl in declarations.filtered(lambda d: d.tax_document_id.file_xml):
            data = Declaration._parse_f0103309(bytes(decl.tax_document_id.file_xml))
            if data and data['esv_annex']:
                decl.esv_annex = True
        editable = declarations - locked
        for field in amount_fields:
            env.add_to_compute(field, editable)
        declarations.flush_recordset()
