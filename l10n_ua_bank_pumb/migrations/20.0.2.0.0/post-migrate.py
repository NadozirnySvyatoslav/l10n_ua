"""#755 (ADR 0017): рахунки ПУМБ — на Open Banking з профілем ПУМБ.

Колонки pumb_* лишаються в таблиці до кінця оновлення (Odoo прибирає їх
разом із полями вже після post-migrate), тож копіюємо їх у ob_* тут, коли
поля ob_* і профіль bank_profile_pumb уже є. Consent-ID, статус і строк
згоди ті самі — клієнту не треба підтверджувати згоду заново.
Повторний запуск нічого не змінює: після першого provider уже не 'pumb'.
"""
import logging

from odoo.tools import SQL

_logger = logging.getLogger(__name__)

TABLE = 'l10n_ua_bank_sync_config'

COLUMNS = (
    ('pumb_environment', 'ob_environment'),
    ('pumb_cert_filename', 'ob_cert_filename'),
    ('pumb_key_filename', 'ob_key_filename'),
    ('pumb_key_password', 'ob_key_password'),
    ('pumb_psu_id_type', 'ob_psu_id_type'),
    ('pumb_psu_id', 'ob_psu_id'),
    ('pumb_corporate_id', 'ob_corporate_id'),
    ('pumb_account_iban', 'ob_account_iban'),
    ('pumb_consent_days', 'ob_consent_days'),
    ('pumb_frequency_per_day', 'ob_frequency_per_day'),
    ('pumb_sandbox_consent_state', 'ob_sandbox_consent_state'),
    ('pumb_consent_id', 'ob_consent_id'),
    ('pumb_consent_status', 'ob_consent_status'),
    ('pumb_consent_valid_to', 'ob_consent_valid_until'),
    ('pumb_authorisation_id', 'ob_authorisation_id'),
    ('pumb_sca_status', 'ob_sca_status'),
    ('pumb_psu_message', 'ob_psu_message'),
    ('pumb_account_resource_id', 'ob_account_resource_id'),
)


def _columns(cr):
    cr.execute("""
        SELECT column_name FROM information_schema.columns
         WHERE table_schema = current_schema() AND table_name = %s
    """, (TABLE,))
    return {row[0] for row in cr.fetchall()}


def migrate(cr, version):
    if not version:
        return
    cr.execute(SQL("SELECT id FROM %s WHERE provider = 'pumb'",
                   SQL.identifier(TABLE)))
    ids = [row[0] for row in cr.fetchall()]
    if not ids:
        return

    existing = _columns(cr)
    pairs = [(old, new) for old, new in COLUMNS
             if old in existing and new in existing]
    skipped = [old for old, _new in COLUMNS if (old, _new) not in pairs]
    if skipped:
        _logger.warning('l10n_ua_bank_pumb: columns not migrated: %s',
                        ', '.join(skipped))
    if pairs:
        cr.execute(SQL(
            "UPDATE %s SET %s WHERE id = ANY(%s)",
            SQL.identifier(TABLE),
            SQL(', ').join(
                SQL('%s = %s', SQL.identifier(new), SQL.identifier(old))
                for old, new in pairs),
            ids))

    cr.execute("""
        SELECT res_id FROM ir_model_data
         WHERE module = 'l10n_ua_bank_pumb' AND name = 'bank_profile_pumb'
           AND model = 'l10n_ua.bank.profile'
    """)
    row = cr.fetchone()
    profile_id = row[0] if row else None
    cr.execute(SQL(
        "UPDATE %s SET provider = 'openbanking', channel = 'api', "
        "bank_profile_id = %s WHERE id = ANY(%s)",
        SQL.identifier(TABLE), profile_id, ids))
    _logger.info('l10n_ua_bank_pumb: %d PUMB account(s) moved to Open Banking '
                 '(profile id %s)', len(ids), profile_id)
