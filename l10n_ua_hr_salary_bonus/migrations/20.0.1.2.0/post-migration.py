"""The tax settings of the bonus types move to their accrual types.

A bonus type held its own tax settings (PDFO, military tax, ESV, 4DF income
type), which the payslip never read: the bonus line always took the accrual
type BONUS. A bonus type now has an accrual type, which the line takes, and
shows the tax settings of that accrual type.

The settings each type held are kept, in the accrual type it gets: BONUS when
they are those of BONUS, otherwise an accrual type of the bonus category with
the same settings, made from BONUS when there is none yet. The old columns
stay in the table as they are. Payslips are not changed.
"""

import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

FLAGS = ('is_taxable_pdfo', 'is_military_tax', 'is_esv_base', 'd4_income_type')


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    _move_tax_settings(env)


def _flags(values):
    return tuple(bool(v) for v in values[:3]) + ((values[3] or '').strip(),)


def _move_tax_settings(env):
    cr = env.cr
    cr.execute("""
        SELECT column_name FROM information_schema.columns
         WHERE table_name = 'hr_bonus_type' AND column_name IN %s
    """, (FLAGS,))
    if len(cr.fetchall()) < len(FLAGS):
        return
    cr.execute("SELECT id, is_taxable_pdfo, is_military_tax, is_esv_base, d4_income_type FROM hr_bonus_type")
    rows = cr.fetchall()
    bonus = env.ref('l10n_ua_hr_salary.accrual_type_bonus')
    AccrualType = env['hr.accrual.type'].with_context(active_test=False)
    by_flags = {_flags([bonus[f] for f in FLAGS]): bonus}
    Types = env['hr.bonus.type'].with_context(active_test=False)
    for type_id, *values in rows:
        flags = _flags(values)
        accrual_type = by_flags.get(flags)
        if not accrual_type:
            bonus_type = Types.browse(type_id)
            accrual_type = AccrualType.search([
                ('category', '=', 'bonus'),
                ('is_taxable_pdfo', '=', flags[0]),
                ('is_military_tax', '=', flags[1]),
                ('is_esv_base', '=', flags[2]),
                ('d4_income_type', '=', flags[3] or False),
            ], limit=1) or bonus.copy({
                'name': '%s (%s)' % (bonus.name, bonus_type.name),
                'code': 'BONUS_%s' % bonus_type.code,
                'is_taxable_pdfo': flags[0],
                'is_military_tax': flags[1],
                'is_esv_base': flags[2],
                'd4_income_type': flags[3] or False,
            })
            by_flags[flags] = accrual_type
            _logger.info('Bonus type %s: tax settings %s kept in accrual type %s (%s)',
                         bonus_type.code, flags, accrual_type.code, accrual_type.id)
        cr.execute("UPDATE hr_bonus_type SET accrual_type_id = %s WHERE id = %s",
                   (accrual_type.id, type_id))
    env['hr.bonus.type'].invalidate_model(['accrual_type_id'])
