import csv
import io
from datetime import date, datetime

from odoo import models, fields, _
from odoo.exceptions import UserError

# Сигнатури файлів Excel: XLSX — zip-архів, XLS — OLE2 (BIFF8).
XLSX_MAGIC = b'PK\x03\x04'
XLS_MAGIC = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'

# Роздільники (у вже декодованому тексті). «ibis» — символ байта 250 (0xFA),
# що в cp1125/cp866 декодується як U+2219 (∙) — класичний роздільник ІБІС/BUH-1.
DELIMITERS = {
    'semicolon': ';',
    'comma': ',',
    'tab': '\t',
    'pipe': '|',
    'ibis': '∙',
}


class L10nUaBankTextFormat(models.AbstractModel):
    """Формат текстової виписки: спільні поля для конфігу рахунку
    («Власний формат») і профілю банку (готовий шаблон, ADR 0017)."""
    _name = 'l10n_ua.bank.text.format.mixin'
    _description = 'Bank Text Statement Format'

    text_delimiter = fields.Selection(
        [('semicolon', '; (крапка з комою)'), ('comma', ', (кома)'),
         ('tab', 'Tab'), ('pipe', '| (вертикальна риска)'),
         ('ibis', '∙ ІБІС (ASCII 250)')],
        string='Delimiter', default='semicolon')
    text_encoding = fields.Selection(
        [('cp1251', 'windows-1251'), ('cp1125', 'cp1125 (укр. DOS)'),
         ('cp866', 'cp866 (DOS)'), ('utf-8', 'UTF-8')],
        string='Encoding', default='cp1251')
    text_skip_rows = fields.Integer(
        string='Skip Header Rows', default=0)
    text_date_format = fields.Char(
        string='Date Format', default='%d.%m.%Y',
        help="Формат дати в файлі (strptime), напр. %d.%m.%Y або %Y-%m-%d.")

    # Номери колонок (0-based). -1 = колонка не використовується.
    text_col_date = fields.Integer(string='Date Column', default=0)
    text_col_debit = fields.Integer(string='Debit Column', default=-1)
    text_col_credit = fields.Integer(string='Credit Column', default=-1)
    text_col_amount = fields.Integer(
        string='Signed Amount Column', default=-1,
        help='Колонка суми зі знаком (якщо Дт/Кт не в окремих колонках).')
    text_col_partner = fields.Integer(string='Counterparty Column', default=-1)
    text_col_account = fields.Integer(string='Counterparty Account Column', default=-1)
    text_col_edrpou = fields.Integer(string='Counterparty EDRPOU Column', default=-1)
    text_col_purpose = fields.Integer(string='Purpose Column', default=-1)
    text_col_docid = fields.Integer(string='Document ID Column', default=-1)
    text_col_currency = fields.Integer(
        string='Currency Column', default=-1,
        help='Колонка валюти рядка (код ISO: UAH або 980). Якщо задана — '
             'рядок з валютою, що не збігається з валютою журналу, '
             'зупиняє імпорт з помилкою.')


class L10nUaBankProfile(models.Model):
    _name = 'l10n_ua.bank.profile'
    _inherit = ['l10n_ua.bank.profile', 'l10n_ua.bank.text.format.mixin']

    # #788: формат файлу банку, який ще не звірено зі зразком виписки, не
    # використовується для імпорту — замість розбору навмання зрозуміла помилка.
    text_format_confirmed = fields.Boolean(
        string='File Format Confirmed', default=True,
        help='Формат файлу звірено з реальним зразком виписки або з офіційним '
             'описом банку. Поки не звірено — імпорт за цим профілем зупиняється '
             'з поясненням, чого бракує.')
    text_format_missing = fields.Text(
        string='What Is Missing',
        help='Чого бракує для формату файлу: який зразок, з якої системи '
             'клієнт-банку, у якому форматі.')


class L10nUaBankSyncConfig(models.Model):
    """Узагальнений текстовий провайдер виписки (BUH-1 / ІБІС / CSV) — #82.

    Формат банку описується мапінгом колонок (роздільник, кодування, номери
    колонок): у профілі банку (канал «файл») або в самому конфізі («Власний
    формат»), тож будь-який delimited-текстовий експорт імпортується без
    окремого парсера на кожен банк. Розбір — рідним файловим каркасом
    (_file_to_payload → _parse_transactions → native-виписка).
    """
    _name = 'l10n_ua.bank.sync.config'
    _inherit = ['l10n_ua.bank.sync.config', 'l10n_ua.bank.text.format.mixin']

    provider = fields.Selection(
        selection_add=[('text', 'Generic Text/CSV (BUH-1, ІБІС…)')],
        ondelete={'text': 'set default'},
    )

    def _l10n_ua_channel_provider(self, channel):
        if channel == 'file':
            return 'text'
        return super()._l10n_ua_channel_provider(channel)

    def _text_fmt(self):
        """Звідки брати формат файлу: профіль банку (канал «файл») або сам
        конфіг («Власний формат»). Поля text_* однакові на обох моделях."""
        self.ensure_one()
        if self.bank_profile_id and self.channel == 'file':
            profile = self.bank_profile_id
            if not profile.text_format_confirmed:
                raise UserError(_(
                    'Формат файлу виписки банку «%(bank)s» ще не підтверджено, '
                    'тому імпорт за профілем банку зупинено.\n%(missing)s\n'
                    'Поки що приберіть профіль банку в налаштуванні рахунку й '
                    'задайте «Власний формат» за своїм файлом.',
                    bank=profile.name,
                    missing=profile.text_format_missing or ''))
            return profile
        return self

    def _source_type(self):
        if self.provider == 'text':
            return 'file'
        return super()._source_type()

    def _file_to_payload(self, content, filename=None):
        if self.provider == 'text':
            content = content or b''
            if content.startswith(XLSX_MAGIC):
                return {'rows': self._text_rows_xlsx(content)}
            if content.startswith(XLS_MAGIC):
                return {'rows': self._text_rows_xls(content)}
            enc = self._text_fmt().text_encoding or 'cp1251'
            return {'text': content.decode(enc, 'replace')}
        return super()._file_to_payload(content, filename)

    # --- Excel: перший аркуш → рядки рядків (той самий мапінг колонок) ---

    def _text_excel_value(self, value):
        """Значення клітинки Excel → рядок, який розбирає текстовий мапінг:
        дата — у форматі дати профілю, ціле число — без «.0»."""
        if value is None:
            return ''
        if isinstance(value, (datetime, date)):
            return value.strftime(self._text_fmt().text_date_format or '%d.%m.%Y')
        if isinstance(value, float):
            return str(int(value)) if value.is_integer() else repr(value)
        return str(value)

    def _text_rows_xlsx(self, content):
        try:
            import openpyxl
        except ImportError:
            raise UserError(_('Для імпорту XLSX потрібна бібліотека openpyxl.'))
        try:
            wb = openpyxl.load_workbook(
                io.BytesIO(content), read_only=True, data_only=True)
        except Exception as e:
            raise UserError(_('Не вдалося прочитати файл XLSX: %s', e))
        try:
            sheet = wb.worksheets[0]
            return [[self._text_excel_value(v) for v in row]
                    for row in sheet.iter_rows(values_only=True)]
        finally:
            wb.close()

    def _text_rows_xls(self, content):
        try:
            import xlrd
        except ImportError:
            raise UserError(_('Для імпорту XLS потрібна бібліотека xlrd.'))
        try:
            book = xlrd.open_workbook(file_contents=content)
        except Exception as e:
            raise UserError(_('Не вдалося прочитати файл XLS: %s', e))
        sheet = book.sheet_by_index(0)
        rows = []
        for r in range(sheet.nrows):
            row = []
            for cell in sheet.row(r):
                value = cell.value
                if cell.ctype == xlrd.XL_CELL_DATE:
                    value = xlrd.xldate_as_datetime(value, book.datemode)
                elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    value = None
                row.append(self._text_excel_value(value))
            rows.append(row)
        return rows

    def _text_records(self, raw_data):
        """Записи файлу як списки клітинок: Excel — готові рядки, текст —
        через csv (роздільник профілю, поля в лапках, подвоєні лапки)."""
        raw_data = raw_data or {}
        if 'rows' in raw_data:
            return raw_data['rows'] or []
        delim = DELIMITERS.get(self._text_fmt().text_delimiter, ';')
        text = raw_data.get('text', '') or ''
        # #794: без кінцевого переводу рядка csv мовчки закриває незакриту
        # лапку на кінці файлу. З \n поле охопить перевід рядка, і нижче
        # спрацює та сама перевірка «незакрита лапка», що й для решти рядків.
        if text and not text.endswith(('\n', '\r')):
            text += '\n'
        reader = csv.reader(
            io.StringIO(text, newline=''),
            delimiter=delim, quotechar='"', doublequote=True)
        records = []
        start = 1
        try:
            for cols in reader:
                # Поле в лапках через кілька рядків файлу — майже завжди
                # незакрита лапка: решта файлу мовчки пішла б в одну клітинку.
                if any('\n' in c or '\r' in c for c in cols):
                    raise UserError(_(
                        'Рядок %(row)s: незакрита лапка — поле охоплює кілька '
                        'рядків файлу. Виправте файл і повторіть імпорт.',
                        row=start))
                records.append(cols)
                start = reader.line_num + 1
        except csv.Error as e:
            raise UserError(_(
                'Рядок %(row)s: не вдалося розібрати CSV: %(error)s',
                row=start, error=e)) from e
        return records

    def _text_check_currency(self, value, rownum):
        """Валюта рядка має збігатися з валютою журналу (код або ISO-номер)."""
        value = (value or '').strip().upper()
        if not value:
            return
        journal = self.journal_id
        currency = journal.currency_id or journal.company_id.currency_id
        accepted = {(currency.name or '').upper()}
        if currency.iso_numeric:
            accepted |= {str(currency.iso_numeric), '%03d' % currency.iso_numeric}
        if value not in accepted:
            raise UserError(_(
                'Рядок %(row)s: валюта «%(value)s» не збігається з валютою '
                'журналу %(journal)s (%(currency)s). Імпорт зупинено.',
                row=rownum, value=value, journal=journal.display_name,
                currency=currency.name))

    @staticmethod
    def _text_num(value):
        value = (value or '').strip().replace(' ', '').replace(',', '.')
        if not value:
            return 0.0
        try:
            return float(value)
        except ValueError:
            return 0.0

    def _text_cell(self, cols, index):
        if index is None or index < 0 or index >= len(cols):
            return ''
        # Лапки CSV уже зняв csv.reader; внутрішні лапки (ТОВ "Назва") — дані.
        return (cols[index] or '').strip()

    def _parse_transactions(self, raw_data):
        if self.provider != 'text':
            return super()._parse_transactions(raw_data)

        fmt = self._text_fmt()
        skip = fmt.text_skip_rows or 0
        transactions = []
        for rownum, cols in enumerate(self._text_records(raw_data), start=1):
            if rownum <= skip or not any((c or '').strip() for c in cols):
                continue
            if fmt.text_col_amount >= 0:
                amount = self._text_num(self._text_cell(cols, fmt.text_col_amount))
            else:
                debit = self._text_num(self._text_cell(cols, fmt.text_col_debit))
                credit = self._text_num(self._text_cell(cols, fmt.text_col_credit))
                amount = credit - debit
            if amount == 0.0:
                continue
            if fmt.text_col_currency >= 0:
                self._text_check_currency(
                    self._text_cell(cols, fmt.text_col_currency), rownum)
            raw_date = self._text_cell(cols, fmt.text_col_date)
            tx_date = ''
            if raw_date:
                try:
                    tx_date = datetime.strptime(
                        raw_date, fmt.text_date_format or '%d.%m.%Y'
                    ).strftime('%Y-%m-%d')
                except ValueError:
                    tx_date = ''
            transactions.append({
                'id': self._text_cell(cols, fmt.text_col_docid),
                'date': tx_date,
                'amount': amount,
                'description': self._text_cell(cols, fmt.text_col_purpose),
                'partner_name': self._text_cell(cols, fmt.text_col_partner),
                'partner_iban': self._text_cell(cols, fmt.text_col_account),
                'partner_edrpou': self._text_cell(cols, fmt.text_col_edrpou),
            })
        return transactions
