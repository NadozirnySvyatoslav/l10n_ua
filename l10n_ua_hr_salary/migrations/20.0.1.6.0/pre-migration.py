"""Рахунки видів нарахувань і утримань переходять у l10n_ua_hr_salary_account.

4 Many2one на account.account (#743, ADR 0016) тепер оголошує місток.
Передаємо йому записи полів і FK-обмеження, щоб оновлення hr_salary не
вважало їх застарілими й не видалило колонки з даними. Якщо місток у базі
не встановлено, колонки й значення лишаються в базі, а поля з'являться,
щойно місток встановлять.
"""
import logging

_logger = logging.getLogger(__name__)

OLD = 'l10n_ua_hr_salary'
NEW = 'l10n_ua_hr_salary_account'
FIELDS = (
    'field_hr_accrual_type__account_debit_id',
    'field_hr_accrual_type__account_credit_id',
    'field_hr_deduction_type__account_debit_id',
    'field_hr_deduction_type__account_credit_id',
)
CONSTRAINTS = (
    'hr_accrual_type_account_debit_id_fkey',
    'hr_accrual_type_account_credit_id_fkey',
    'hr_deduction_type_account_debit_id_fkey',
    'hr_deduction_type_account_credit_id_fkey',
)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE ir_model_data SET module = %s
         WHERE module = %s AND model = 'ir.model.fields' AND name IN %s
           AND NOT EXISTS (SELECT 1 FROM ir_model_data d2
                            WHERE d2.module = %s
                              AND d2.name = ir_model_data.name)
    """, (NEW, OLD, FIELDS, NEW))
    moved = cr.rowcount
    cr.execute("SELECT id, state FROM ir_module_module WHERE name = %s",
               (NEW,))
    row = cr.fetchone()
    if row:
        cr.execute("""
            UPDATE ir_model_constraint SET module = %s
             WHERE name IN %s
               AND module = (SELECT id FROM ir_module_module WHERE name = %s)
        """, (row[0], CONSTRAINTS, OLD))
    _logger.info('#743: %s field(s) moved to %s', moved, NEW)
    if moved and (not row or row[1] not in ('installed', 'to upgrade')):
        _logger.warning(
            '#743: рахунки видів нарахувань і утримань (account_debit_id, '
            'account_credit_id) тепер у модулі %s, а його не встановлено. '
            'Дані збережено в базі; щоб побачити поля, встановіть %s.',
            NEW, NEW)
