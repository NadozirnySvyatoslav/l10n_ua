"""Прив'язка xml-id довідника банків до записів, доданих вручну (#786).

На `l10n_ua.bank` стоїть UNIQUE(mfo): новий банк у даних модуля, якого
користувач уже додав руками, валить оновлення. Перед завантаженням даних
прив'язуємо xml-id до наявного запису за МФО.
"""

MODULE = 'l10n_ua_account_base'


def bind_bank_xmlids(cr, banks):
    """Для кожного {xml-id: МФО} без xml-id прив'язати його до наявного банку.

    Запис банку (назву, активність) не змінює й не видаляє; xml-id ставить з
    noupdate=True, щоб оновлення модуля не перетерло назву користувача.
    Повертає список (xml-id, id банку) для щойно прив'язаних.
    """
    bound = []
    for name, mfo in banks.items():
        cr.execute(
            "SELECT 1 FROM ir_model_data WHERE module = %s AND name = %s",
            (MODULE, name))
        if cr.fetchone():
            continue
        cr.execute("SELECT id FROM l10n_ua_bank WHERE mfo = %s", (mfo,))
        row = cr.fetchone()
        if not row:
            continue
        cr.execute("""
            INSERT INTO ir_model_data
                   (module, name, model, res_id, noupdate,
                    create_date, write_date)
            VALUES (%s, %s, 'l10n_ua.bank', %s, TRUE,
                    NOW() AT TIME ZONE 'UTC', NOW() AT TIME ZONE 'UTC')
        """, (MODULE, name, row[0]))
        bound.append((name, row[0]))
    return bound
