"""#755 (ADR 0017): сертифікат і ключ ПУМБ — у поля Open Banking.

Сертифікат і ключ зберігаються вкладеннями (attachment=True) з
res_field='pumb_cert_file' / 'pumb_key_file'. Поля pumb_* у 20.0.2.0.0
прибрано, тож вкладення перепривʼязуємо до ob_cert_file / ob_key_file до
завантаження моделі. Решту полів і provider переносить post-migrate.
"""
import logging

_logger = logging.getLogger(__name__)

ATTACHMENT_FIELDS = (
    ('pumb_cert_file', 'ob_cert_file'),
    ('pumb_key_file', 'ob_key_file'),
)


def migrate(cr, version):
    if not version:
        return
    for old, new in ATTACHMENT_FIELDS:
        cr.execute("""
            UPDATE ir_attachment att
               SET res_field = %s
              FROM l10n_ua_bank_sync_config cfg
             WHERE att.res_model = 'l10n_ua.bank.sync.config'
               AND att.res_field = %s
               AND att.res_id = cfg.id
               AND cfg.provider = 'pumb'
        """, (new, old))
        if cr.rowcount:
            _logger.info('l10n_ua_bank_pumb: %s -> %s, %d attachment(s)',
                         old, new, cr.rowcount)
