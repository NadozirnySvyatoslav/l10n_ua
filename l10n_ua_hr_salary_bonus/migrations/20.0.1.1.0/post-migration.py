"""Bonus types of each company.

* The multi-company restrictions of the bonus types and of the bonuses are
  under noupdate, so the data file does not change them on update: they now
  keep the records of the companies of the switcher only, since a type and a
  bonus always have a company (the company of a bonus has been required from
  the start).
* Every company gets the standard types it does not have yet. Types the
  companies have are left as they are.
* The standard types used to be created in the company the module was
  installed in only, so a bonus of another company could point to a type of
  that company. A bonus now takes a type of its own company: such a bonus
  points to the type of its company with the same code, a copy of the type
  made when the company has none. Only the reference changes: amounts,
  states and payslips stay as they are.
"""

import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    for xmlid in ('l10n_ua_hr_salary_bonus.hr_bonus_type_company_rule',
                  'l10n_ua_hr_salary_bonus.hr_bonus_company_rule'):
        rule = env.ref(xmlid, raise_if_not_found=False)
        if rule:
            rule.domain = "[('company_id', 'in', company_ids)]"
    created = env['hr.bonus.type']._seed_company_types()
    if created:
        _logger.info('Standard bonus types created in the companies: %s', len(created))
    _repoint_bonuses(env)


def _repoint_bonuses(env):
    cr = env.cr
    cr.execute("""
        SELECT DISTINCT b.bonus_type_id, b.company_id
          FROM hr_bonus b
          JOIN hr_bonus_type t ON t.id = b.bonus_type_id
         WHERE t.company_id != b.company_id
    """)
    pairs = cr.fetchall()
    Types = env['hr.bonus.type'].with_context(active_test=False)
    for type_id, company_id in pairs:
        foreign = Types.browse(type_id)
        own = Types.search([('company_id', '=', company_id), ('code', '=', foreign.code)], limit=1) \
            or foreign.copy({'company_id': company_id, 'active': foreign.active})
        cr.execute("""
            UPDATE hr_bonus SET bonus_type_id = %s
             WHERE bonus_type_id = %s AND company_id = %s
        """, (own.id, type_id, company_id))
        _logger.info('Bonuses of company %s moved from bonus type %s to %s (%s)',
                     company_id, type_id, own.id, own.code)
    if pairs:
        env['hr.bonus'].invalidate_model(['bonus_type_id'])
