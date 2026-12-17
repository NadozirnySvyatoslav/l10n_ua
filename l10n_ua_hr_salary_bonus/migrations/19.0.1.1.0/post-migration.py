"""Bonus types of each company, their accrual types, one payslip line per bonus.

* The multi-company rule of the bonus types (under noupdate) now keeps the
  types of the companies of the switcher only: a type always has a company.
* The bonus types with a standard code get the accrual type of their
  template (a quarterly bonus: BONUS_Q, an annual one: BONUS_Y); the others
  keep BONUS. The bonuses take the accrual type of their type.
* Every company gets the standard types it does not have yet.
* The bonus lines of the payslips were manual lines, so a recomputation kept
  them and could add the bonus again. The lines are matched to their bonus by
  the bonus reference in their notes. In a payslip that can still change the
  line becomes auto-generated: the next computation builds it again from the
  bonus, once, or drops it when the bonus is now in another payslip. In a
  payslip already done the line is only linked to the bonus it paid. A bonus
  linked to a payslip that can still change but has no line there is
  released, so that the computation adds it again.
"""

import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

OPEN_PAYSLIP_STATES = ('draft', 'verify')


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    rule = env.ref('l10n_ua_hr_salary_bonus.hr_bonus_type_company_rule', raise_if_not_found=False)
    if rule:
        rule.domain_force = "[('company_id', 'in', company_ids)]"
    _set_accrual_types(env)
    created = env['hr.bonus.type']._seed_company_types()
    if created:
        _logger.info('Standard bonus types created in the companies: %s', len(created))
    _link_payslip_lines(env)


def _set_accrual_types(env):
    Types = env['hr.bonus.type'].with_context(active_test=False)
    for template in env['hr.bonus.type.template'].search([]):
        Types.search([('code', '=', template.code)]).write({'accrual_type_id': template.accrual_type_id.id})
    Bonus = env['hr.bonus']
    bonuses = Bonus.search([])
    env.add_to_compute(Bonus._fields['accrual_type_id'], bonuses)
    bonuses.flush_recordset(['accrual_type_id'])


def _link_payslip_lines(env):
    Line = env['hr.payslip.accrual']
    lines = Line.search([
        ('bonus_id', '=', False),
        ('is_auto_generated', '=', False),
        ('accrual_type_id.category', '=', 'bonus'),
        ('notes', 'like', ': '),
    ])
    by_reference = {}
    for line in lines:
        reference = line.notes.rpartition(': ')[2].strip()
        by_reference[reference] = by_reference.get(reference, Line) | line
    linked = Line
    for bonus in env['hr.bonus'].search([('name', 'in', list(by_reference))]):
        for line in by_reference[bonus.name]:
            payslip = line.payslip_id
            if payslip.employee_id != bonus.employee_id:
                continue
            if payslip.state in OPEN_PAYSLIP_STATES:
                line.write({'bonus_id': bonus.id, 'is_auto_generated': True})
            elif payslip == bonus.payslip_id:
                line.bonus_id = bonus
            else:
                continue
            linked |= line
    _logger.info('Payslip lines linked to their bonus: %s; manual bonus lines left as they are: %s',
                 len(linked), len(lines - linked))
    released = env['hr.bonus']
    for bonus in env['hr.bonus'].search([('payslip_id.state', 'in', OPEN_PAYSLIP_STATES)]):
        if not Line.search_count([('payslip_id', '=', bonus.payslip_id.id), ('bonus_id', '=', bonus.id)], limit=1):
            released |= bonus
    released.write({'payslip_id': False})
    if released:
        _logger.info('Bonuses released from a payslip without their line: %s', ', '.join(released.mapped('name')))
