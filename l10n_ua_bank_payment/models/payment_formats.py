"""Файли платіжних доручень для імпорту в клієнт-банки.

Кожен формат — за офіційним описом банку (посилання біля функції). Нічого не
вгадуємо: якщо поле в описі необов'язкове, а даних немає, — лишаємо порожнім.

Рядок платежу передається як словник:
    number, date, amount, purpose, vat_amount,
    payer_name, payer_code, payer_iban,
    name, code, iban
"""
from lxml import etree

# МФО банку платника (символи 5–10 IBAN) → формат за замовчуванням.
FORMAT_BY_MFO = {
    '380805': 'ibank2',      # Райффайзен Банк — «Райффайзен Бізнес Онлайн»
    '351005': 'ibank2',      # УкрСиббанк — UKRSIB business
    '307123': 'ibank2',      # VST Bank (Банк Восток) — iBank 2 UA
    '322313': 'ifobs_xml',   # Укрексімбанк — iFOBS
    '300614': 'corpex_txt',  # Креді Агріколь — CORPEX
}

FORMATS = [
    ('ibank2', 'iBank2UA (Райффайзен, УкрСиббанк, VST)'),
    ('ifobs_xml', 'iFOBS XML (Укрексімбанк)'),
    ('corpex_txt', 'CORPEX TXT (Креді Агріколь)'),
    ('xml', 'XML (узагальнений пакет)'),
]

EXTENSIONS = {'ibank2': 'txt', 'ifobs_xml': 'xml', 'corpex_txt': 'txt', 'xml': 'xml'}


def format_for_iban(iban):
    return FORMAT_BY_MFO.get((iban or '')[4:10])


def _one_line(value):
    return ' '.join((value or '').split())


def _cut(value, size):
    return _one_line(value)[:size]


def _encode(text):
    # Символи поза windows-1251 (емодзі тощо) клієнт-банк не прийме: замінюємо на «?».
    return text.encode('cp1251', errors='replace')


# ---------------------------------------------------------------------------
# iBank2UA, Content-Type=doc/ua_payment
# Райффайзен: «Інструкція щодо імпорту та експорту даних», розд. 1.3
#   https://raiffeisen.ua/storage/files/instruktsiya-shchodo-importu-ta-eksportu-danikh-z-01042023-1-1.pdf
# УкрСиббанк: керівництво UKRSIB business, Додаток 2 (iBank)
#   https://ukrsibbank.com/wp-content/uploads/legal_documents/instruction_ukrsib_business.pdf
# Спільне для обох: DATE_DOC і NUM_DOC заповнюємо (у УкрСиббанку обов'язкові),
# CLN_OKPO — теж (обов'язковий у Райффайзена); коди країн не передаємо (у банків
# різні формати: 3 цифри / 2 літери), МФО не потрібні для IBAN.
# ---------------------------------------------------------------------------
def render_ibank2(rows):
    out = ['Content-Type=doc/ua_payment', '']
    for row in rows:
        out += [
            'DATE_DOC=%s' % row['date'].strftime('%d.%m.%Y'),
            'NUM_DOC=%s' % _cut(row['number'], 10),
            'AMOUNT=%.2f' % row['amount'],
            'CLN_NAME=%s' % _cut(row['payer_name'], 40),
            'CLN_OKPO=%s' % row['payer_code'],
            'CLN_ACCOUNT=%s' % row['payer_iban'],
            'RCPT_NAME=%s' % _cut(row['name'], 40),
            'RCPT_OKPO=%s' % row['code'],
            'RCPT_ACCOUNT=%s' % row['iban'],
            'PAYMENT_DETAILS=%s' % _cut(row['purpose'], 160),
            '',
        ]
    return _encode('\r\n'.join(out))


# ---------------------------------------------------------------------------
# iFOBS: «UA_Імпорт з XML-файлу фіксованої структури у форматі ANSI»
#   Укрексімбанк, посібник iFOBS.Autoclient, розд. 4.1:
#   https://www.eximb.com/assets/files/download/ifobs-autoclient-manual.pdf
#   Повний опис атрибутів — «Опис форматів імпорту та експорту» iFOBS, розд. 2.1.3.
# AMOUNT — у копійках (ціле), DOCUMENTDATE — YYYYMMDD, атрибути у верхньому регістрі.
# ---------------------------------------------------------------------------
def render_ifobs_xml(rows):
    root = etree.Element('ROWDATA')
    for row in rows:
        attrs = {
            'DOCUMENTDATE': row['date'].strftime('%Y%m%d'),
            'DOCUMENTNO': _cut(row['number'], 10),
            'AMOUNT': str(int(round(row['amount'] * 100))),
            'IBAN': row['payer_iban'],
            'CORRIBAN': row['iban'],
            'CORRIDENTIFYCODE': row['code'],
            'CORRSNAME': _cut(row['name'], 140),  # 140 за ISO 20022 (до СЕП-4 — 38)
            'DETAILSOFPAYMENT': _cut(row['purpose'], 160),
        }
        # 9 цифр — не ЄДРПОУ: треба вказати тип отримувача (0 — податковий
        # номер юрособи, 1 — ID-картка). Без ID-карток у нас це податковий номер.
        if len(row['code']) == 9:
            attrs['CORRCLIENTTYPE'] = '0'
        etree.SubElement(root, 'ROW', attrs)
    return etree.tostring(root, xml_declaration=True, encoding='windows-1251',
                          pretty_print=True)


# ---------------------------------------------------------------------------
# CORPEX (Креді Агріколь), «Імпорт платіжної інструкції в національній валюті
# (текстовий формат)», СЕП-4: 59 полів через «|», windows-1251, дата DD.MM.YYYY.
#   https://credit-agricole.ua/en/privatnym-kliyentam/iso-20022
#   (архів з описом UAH_Payment_Import_TXT_SEP4_UKR.pdf і зразком UAH_IBAN_SEP4.txt)
# Блоки адреси й дати народження лишаємо порожніми: вони обов'язкові лише для
# типів ідентифікатора NA/TRAN/UNKN; фактичних платника й отримувача немає (0).
# ---------------------------------------------------------------------------
def _corpex_id_type(code):
    if len(code) == 8:
        return 'USRC'    # код ЄДРПОУ
    if len(code) == 9:
        return 'TRAN'    # реєстраційний номер платника податків
    return 'RNRCT'       # РНОКПП фізособи


def render_corpex_txt(rows):
    lines = []
    for index, row in enumerate(rows, start=1):
        vat = row.get('vat_amount') or 0.0
        vat_text = 'В т. ч. ПДВ %.2f грн.' % vat if vat > 0 else 'Без ПДВ'
        fields = [''] * 59
        fields[0] = str(index)
        fields[1] = row['payer_iban']
        fields[2] = _cut(row['number'], 35)
        fields[3] = row['date'].strftime('%d.%m.%Y')
        fields[4] = '%.2f' % row['amount']
        fields[5] = _cut(row['purpose'], 420).replace('|', '/')
        fields[6] = vat_text
        fields[7] = row['iban']
        fields[10] = _cut(row['name'], 140).replace('|', '/')
        fields[11] = '804'
        fields[12] = _corpex_id_type(row['code'])
        fields[13] = row['code']
        fields[27] = '0'   # фактичного отримувача немає
        fields[43] = '0'   # фактичного платника немає
        lines.append('|'.join(fields))
    return _encode('\r\n'.join(lines) + '\r\n')


RENDERERS = {
    'ibank2': render_ibank2,
    'ifobs_xml': render_ifobs_xml,
    'corpex_txt': render_corpex_txt,
}
