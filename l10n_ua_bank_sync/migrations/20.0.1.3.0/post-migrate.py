"""Заповнити l10n_ua_import_fp для наявних рядків виписок (ADR 0017, #755).

Формула повторює L10nUaBankSyncJob._trans_fingerprints:
md5(журнал | дата | сума, 2 знаки | IBAN без пробілів, великими | n),
n — порядковий номер однакової комбінації (у порядку id рядків).
Ідемпотентно: чіпає лише рядки з порожнім fp; n рахується по всіх рядках
комбінації, тож повторний запуск дає ті самі значення.
"""


def fill_import_fp(cr):
    cr.execute("""
        WITH keyed AS (
            SELECT l.id,
                   l.l10n_ua_import_fp AS fp,
                   l.journal_id::text || '|' || to_char(m.date, 'YYYY-MM-DD')
                   || '|' || round(l.amount::numeric, 2)::text
                   || '|' || upper(replace(coalesce(l.account_number, ''),
                                           ' ', '')) AS base
              FROM account_bank_statement_line l
              JOIN account_move m ON m.id = l.move_id
        ), numbered AS (
            SELECT id, fp, md5(base || '|' || row_number() OVER (
                       PARTITION BY base ORDER BY id)::text) AS new_fp
              FROM keyed
        )
        UPDATE account_bank_statement_line l
           SET l10n_ua_import_fp = n.new_fp
          FROM numbered n
         WHERE n.id = l.id AND n.fp IS NULL
    """)
    return cr.rowcount


def migrate(cr, version):
    fill_import_fp(cr)
