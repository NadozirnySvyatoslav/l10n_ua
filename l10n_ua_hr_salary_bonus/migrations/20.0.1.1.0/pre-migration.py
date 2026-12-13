"""Bonus types become types of their companies.

Runs before the models are loaded, since the company of a bonus type becomes
required.

The standard types created at installation stay the types of the company
they were created in, and lose their xmlid: from now on they are records of
that company, not of the data file. The other companies get theirs from the
standard templates in the post-migration.

A type without company was shared by all companies. Each company gets a copy
of its own, unless it already has a type with the same code, and the records
of the company that pointed to the shared type (its bonuses, and any other
table with a company) now point to the type of the company. The shared type
is archived in the first company, with its id added to its code, so that it
clashes with no type of that company. Only the reference changes: amounts,
states and payslips stay as they are.
"""

import logging

from odoo.tools import SQL

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        DELETE FROM ir_model_data
         WHERE module = 'l10n_ua_hr_salary_bonus'
           AND model = 'hr.bonus.type'
    """)
    _split_shared_types(cr)


def _company_references(cr):
    """``(table, column)`` of the foreign keys to ``hr_bonus_type`` in the
    tables that have a company."""
    cr.execute("""
        SELECT rel.relname, att.attname
          FROM pg_constraint con
          JOIN pg_class rel ON rel.oid = con.conrelid
          JOIN pg_attribute att ON att.attrelid = con.conrelid AND att.attnum = ANY(con.conkey)
         WHERE con.contype = 'f'
           AND con.confrelid = 'hr_bonus_type'::regclass
           AND EXISTS (
               SELECT 1 FROM information_schema.columns col
                WHERE col.table_name = rel.relname AND col.column_name = 'company_id'
           )
    """)
    return cr.fetchall()


def _split_shared_types(cr):
    cr.execute("SELECT id, code FROM hr_bonus_type WHERE company_id IS NULL ORDER BY id")
    shared = cr.fetchall()
    if not shared:
        return
    cr.execute("SELECT id FROM res_company ORDER BY id")
    companies = [row[0] for row in cr.fetchall()]
    cr.execute("""
        SELECT column_name FROM information_schema.columns
         WHERE table_name = 'hr_bonus_type' AND column_name NOT IN ('id', 'company_id')
    """)
    columns = SQL(', ').join(SQL.identifier(row[0]) for row in cr.fetchall())
    references = _company_references(cr)
    for type_id, code in shared:
        for company_id in companies:
            cr.execute("""
                SELECT id FROM hr_bonus_type
                 WHERE company_id = %s AND code = %s
              ORDER BY active DESC, id
                 LIMIT 1
            """, (company_id, code))
            row = cr.fetchone()
            if row:
                target_id = row[0]
            else:
                cr.execute(SQL(
                    "INSERT INTO hr_bonus_type (%s, company_id) SELECT %s, %s FROM hr_bonus_type WHERE id = %s "
                    "RETURNING id",
                    columns, columns, company_id, type_id,
                ))
                target_id = cr.fetchone()[0]
            for table, column in references:
                cr.execute(SQL(
                    "UPDATE %s SET %s = %s WHERE %s = %s AND company_id = %s",
                    SQL.identifier(table), SQL.identifier(column), target_id,
                    SQL.identifier(column), type_id, company_id,
                ))
        cr.execute("""
            UPDATE hr_bonus_type
               SET company_id = %s, active = FALSE, code = code || %s
             WHERE id = %s
        """, (companies[0], '-%s' % type_id, type_id))
        _logger.info('Shared bonus type %s (id %s) copied into the companies and archived', code, type_id)
