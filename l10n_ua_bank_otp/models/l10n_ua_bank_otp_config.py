"""Провайдер ОТП Банку — імпорт виписки Click OTPay (iFOBS) з файлу XLS / XLSX.

Публічного опису полів виписки банк не дає («Опис форматів імпорту та
експорту» — лише через менеджера), тож колонки шукаються не за позицією,
а за назвами в шапці таблиці (HEADERS). Рахунок виписки береться з колонки
«Рахунок» або з рядка над шапкою / заголовка розділу (iFOBS формує виписку
до 50 рахунків в одному файлі) і звіряється з IBAN журналу.
"""

import base64
import logging
import re
from datetime import date, datetime, timedelta

from odoo import _, fields, models
from odoo.exceptions import UserError

from odoo.addons.l10n_ua_bank_sync.tools import spreadsheet

_logger = logging.getLogger(__name__)

# Назви колонок шапки (у нормалізованому вигляді, див. _otp_norm).
HEADERS = {
    'date': ('дата операції', 'дата проводки', 'дата проведення', 'дата'),
    'doc_no': ('№ документа', 'номер документа', '№ док.', '№ док', '№',
               'документ', 'номер'),
    'debit': ('дебет', 'сума дебет', 'сума за дебетом', 'обороти дебет',
              'списання'),
    'credit': ('кредит', 'сума кредит', 'сума за кредитом', 'обороти кредит',
               'зарахування'),
    'account': ('рахунок', 'рахунок клієнта', 'номер рахунку', 'iban',
                'iban рахунку', 'власний рахунок'),
    'currency': ('валюта', 'код валюти'),
    'partner_name': ('кореспондент', 'назва кореспондента', 'контрагент',
                     'найменування кореспондента'),
    'partner_iban': ('рахунок кореспондента', 'iban кореспондента',
                     'рахунок контрагента', 'iban контрагента'),
    'partner_edrpou': ('єдрпоу кореспондента', 'код кореспондента',
                       'єдрпоу контрагента', 'код контрагента',
                       'єдрпоу/дрфо кореспондента'),
    'purpose': ('призначення платежу', 'призначення'),
}
OPENING_LABELS = ('вхідний залишок', 'залишок на початок')
CLOSING_LABELS = ('вихідний залишок', 'залишок на кінець')
IBAN_RE = re.compile(r'UA\d{27}')
CURRENCY_ALIASES = {'ГРН': 'UAH', 'ГРН.': 'UAH'}
# Позначка валюти в текстовій сумі («500,00 грн», «UAH 12.5»).
AMOUNT_CURRENCY_RE = re.compile(r'^(?:грн\.?|uah|₴)|(?:грн\.?|uah|₴)$')
AMOUNT_RE = re.compile(r'[-+]?\d+(?:\.\d+)?')


class L10nUaBankSyncConfig(models.Model):
    _inherit = 'l10n_ua.bank.sync.config'

    provider = fields.Selection(
        selection_add=[('otp', 'ОТП Банк (Click OTPay, файл)')],
        ondelete={'otp': 'set default'},
    )

    def _fetch_from_bank(self, date_from, date_to):
        if self.provider != 'otp':
            return super()._fetch_from_bank(date_from, date_to)
        raise UserError(_(
            'ОТП Банк — файловий провайдер: API виписок для юросіб банк не '
            'надає. Збережіть виписку в Click OTPay у файл XLS і завантажте '
            'кнопкою «Імпорт виписки ОТП».'))

    def _source_type(self):
        if self.provider == 'otp':
            return 'file'
        return super()._source_type()

    def _file_to_payload(self, content, filename=None):
        if self.provider == 'otp':
            return {'otp_file_b64': base64.b64encode(content).decode('ascii')}
        return super()._file_to_payload(content, filename)

    def action_otp_open_import(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Імпорт виписки з файлу'),
            'res_model': 'l10n_ua.bank.statement.import',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_config_id': self.id},
        }

    # ------------------------------------------------------------------
    # Розбір
    # ------------------------------------------------------------------

    def _parse_transactions(self, raw_data):
        if self.provider != 'otp':
            return super()._parse_transactions(raw_data)
        return self._otp_statement(raw_data)['transactions']

    def _extract_balances(self, raw_data):
        if self.provider != 'otp':
            return super()._extract_balances(raw_data)
        return self._otp_statement(raw_data)['balances']

    def _statement_line_vals(self, trans):
        vals = super()._statement_line_vals(trans)
        if self.provider == 'otp' and trans.get('doc_no'):
            vals['ref'] = trans['doc_no']
        return vals

    def _otp_rows(self, raw_data):
        b64 = (raw_data or {}).get('otp_file_b64', '')
        if not b64:
            raise UserError(_('Файл виписки ОТП порожній.'))
        content = base64.b64decode(b64)
        try:
            if spreadsheet.is_xls(content):
                return spreadsheet.read_xls_rows(content)
            if content[:2] == b'PK':
                return spreadsheet.read_xlsx_rows(content)
        except ImportError as e:
            raise UserError(_(
                'Для читання Excel-файлу бракує бібліотеки Python: %s') % e) from e
        except Exception as e:  # пошкоджений файл
            raise UserError(_(
                'Не вдалося прочитати файл виписки ОТП як XLS / XLSX: %s') % e) from e
        raise UserError(_(
            'Файл не схожий на виписку Click OTPay: очікується XLS або XLSX. '
            'Формат BOL поки не підтримується.'))

    def _otp_journal_iban(self):
        bank_account = self.journal_id.bank_account_id
        iban = self._otp_iban(bank_account.acc_number)
        if not iban:
            raise UserError(_(
                'У банківському журналі «%s» не вказано рахунок (IBAN) — '
                'без нього не можна перевірити, що виписка саме для нього.')
                % self.journal_id.display_name)
        return iban

    def _otp_statement(self, raw_data):
        """Рухи й залишки рахунку журналу з файлу виписки.

        Повертає {'transactions': [...], 'balances': (opening, closing)}.
        Рядки інших рахунків файлу пропускаються; якщо рахунку журналу у
        файлі немає — UserError.
        """
        self.ensure_one()
        journal_iban = self._otp_journal_iban()
        rows = self._otp_rows(raw_data)

        columns = None
        header_found = False
        current_account = ''
        accounts = set()
        balances = {}
        transactions = []
        foreign = 0
        for row_no, row in enumerate(rows, 1):
            cells = [self._otp_text(v) for v in row]
            if not any(cells):
                continue
            header = self._otp_header(cells)
            if header:
                columns = header
                header_found = True
                continue
            if columns:
                trans = self._otp_transaction(row, cells, columns, row_no)
                if trans is not None:
                    if not trans:  # рух з нульовою сумою
                        continue
                    account = trans.pop('account') or current_account
                    if account:
                        accounts.add(account)
                    if account != journal_iban:
                        foreign += 1
                        continue
                    transactions.append(trans)
                    continue
            # Рядок поза рухами: залишок або заголовок розділу з рахунком.
            first = next(i for i, c in enumerate(cells) if c)
            label = cells[first].lower()
            balance_key = (
                0 if label.startswith(OPENING_LABELS)
                else 1 if label.startswith(CLOSING_LABELS) else None)
            if balance_key is not None:
                amount = self._otp_first_amount(row[first + 1:])
                if amount is not None and current_account:
                    balances.setdefault(
                        current_account, [None, None])[balance_key] = amount
                continue
            ibans = IBAN_RE.findall(''.join(cells).replace(' ', '').upper())
            if ibans:
                current_account = ibans[0]
                accounts.add(current_account)

        if not header_found:
            raise UserError(_(
                'Файл не схожий на виписку Click OTPay: не знайдено шапку '
                'таблиці з колонками «Дата», «Дебет», «Кредит».'))
        if not accounts:
            raise UserError(_(
                'У файлі виписки не знайдено рахунку (IBAN) — не можна '
                'перевірити, що виписка для журналу «%s».')
                % self.journal_id.display_name)
        if journal_iban not in accounts:
            raise UserError(_(
                'Виписка не для цього рахунку: у файлі %(file)s, у журналі '
                '«%(journal)s» — %(iban)s.') % {
                    'file': ', '.join(sorted(accounts)),
                    'journal': self.journal_id.display_name,
                    'iban': journal_iban,
                })
        if foreign:
            _logger.info('OTP statement: %s row(s) of other accounts skipped '
                         '(journal %s)', foreign, journal_iban)

        self._otp_check_currency(transactions)
        self._otp_number_duplicates(transactions)

        opening, closing = balances.get(journal_iban, (None, None))
        if opening is None or closing is None:
            opening = closing = None
        return {'transactions': transactions, 'balances': (opening, closing)}

    def _otp_header(self, cells):
        found = {}
        for idx, cell in enumerate(cells):
            norm = self._otp_norm(cell)
            for key, aliases in HEADERS.items():
                if key not in found and norm in aliases:
                    found[key] = idx
                    break
        if {'date', 'debit', 'credit'} <= found.keys():
            return found
        return None

    def _otp_transaction(self, row, cells, columns, row_no):
        def cell(key):
            idx = columns.get(key)
            return cells[idx] if idx is not None and idx < len(cells) else ''

        def raw(key):
            idx = columns.get(key)
            return row[idx] if idx is not None and idx < len(row) else ''

        op_date = self._otp_date(raw('date'))
        if not op_date:
            return None
        doc_no = self._otp_code(raw('doc_no'))
        debit = self._otp_cell_amount(raw('debit'), row_no, _('Дебет'), doc_no)
        credit = self._otp_cell_amount(raw('credit'), row_no, _('Кредит'), doc_no)
        # Кт — надходження (+), Дт — списання (−).
        amount = round(credit - debit, 2)
        if not amount:
            return {}
        partner_iban = self._otp_iban(cell('partner_iban')) or cell('partner_iban')
        edrpou = self._otp_code(raw('partner_edrpou'))
        if edrpou.isdigit() and len(edrpou) < 8:
            edrpou = edrpou.zfill(8)
        return {
            'id': 'otp:%s:%s:%.2f:%s' % (doc_no, op_date, amount, partner_iban),
            'date': op_date,
            'amount': amount,
            'doc_no': doc_no,
            'description': cell('purpose'),
            'partner_name': cell('partner_name'),
            'partner_iban': partner_iban,
            'partner_edrpou': edrpou,
            'currency': cell('currency'),
            'account': self._otp_iban(cell('account')),
        }

    def _otp_check_currency(self, transactions):
        journal = self.journal_id
        journal_currency = journal.currency_id or journal.company_id.currency_id
        for code in {t.pop('currency', '') for t in transactions} - {''}:
            currency = self._otp_currency(code)
            if currency != journal_currency:
                raise UserError(_(
                    'Валюта виписки %(file)s не збігається з валютою журналу '
                    '«%(journal)s» (%(currency)s). Імпортуйте валютний рахунок '
                    'в окремий журнал у його валюті.') % {
                        'file': code,
                        'journal': journal.display_name,
                        'currency': journal_currency.name,
                    })

    def _otp_currency(self, code):
        code = CURRENCY_ALIASES.get(code.strip().upper(), code.strip().upper())
        Currency = self.env['res.currency'].with_context(active_test=False)
        if code.isdigit():
            return Currency.search([('iso_numeric', '=', int(code))], limit=1)
        return Currency.search([('name', '=', code)], limit=1)

    @staticmethod
    def _otp_number_duplicates(transactions):
        """Однакові рядки в одному файлі (комісії без № документа) не
        склеюються дедупом: другий і далі отримують номер входження.
        Повторний імпорт того самого файлу дає ті самі ключі."""
        counts = {}
        for trans in transactions:
            uid = trans['id']
            counts[uid] = counts.get(uid, 0) + 1
            if counts[uid] > 1:
                trans['id'] = '%s#%s' % (uid, counts[uid])

    # ------------------------------------------------------------------
    # Значення клітинок
    # ------------------------------------------------------------------

    @staticmethod
    def _otp_text(value):
        if value is None:
            return ''
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return ' '.join(str(value).split())

    @staticmethod
    def _otp_norm(text):
        return ' '.join((text or '').lower().split()).rstrip(':').strip()

    @classmethod
    def _otp_code(cls, value):
        """Номер документа / ЄДРПОУ: числова клітинка 123.0 → '123'."""
        return cls._otp_text(value)

    @staticmethod
    def _otp_iban(value):
        iban = re.sub(r'\s', '', str(value or '')).upper()
        return iban if IBAN_RE.fullmatch(iban) else ''

    @staticmethod
    def _otp_amount(value):
        """Сума з клітинки: число або текст «1 234,56», «1.234,56»,
        «500,00 грн», «UAH 12.5». Порожня клітинка або прочерк — None;
        текст, який не розібрати, — теж None (див. _otp_cell_amount)."""
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            return float(value)
        text = re.sub(r'\s', '', str(value or '')).lower()
        text = AMOUNT_CURRENCY_RE.sub('', text)
        if text in ('', '-', '–', '—'):
            return None
        if ',' in text and '.' in text:
            # Десятковий — останній роздільник, інший — тисячі.
            thousands = '.' if text.rfind(',') > text.rfind('.') else ','
            text = text.replace(thousands, '').replace(',', '.')
        elif text.count(',') > 1 or text.count('.') > 1:
            text = text.replace(',', '').replace('.', '')
        else:
            text = text.replace(',', '.')
        if not AMOUNT_RE.fullmatch(text):
            return None
        return float(text)

    def _otp_cell_amount(self, value, row_no, column, doc_no):
        """Сума Дебет / Кредит рядка руху: непорожня клітинка, яку не
        розібрано, — UserError, а не тихий пропуск рядка."""
        amount = self._otp_amount(value)
        if amount is None and self._otp_text(value) not in ('', '-', '–', '—'):
            raise UserError(_(
                'Рядок %(row)s файлу виписки (№ документа %(doc)s): не вдалося '
                'розібрати суму «%(value)s» у колонці «%(column)s».') % {
                    'row': row_no,
                    'doc': doc_no or '—',
                    'value': self._otp_text(value),
                    'column': column,
                })
        return amount or 0.0

    @classmethod
    def _otp_first_amount(cls, values):
        for value in values:
            amount = cls._otp_amount(value)
            if amount is not None:
                return amount
        return None

    @staticmethod
    def _otp_date(value):
        """Дата операції як 'РРРР-ММ-ДД' або '' (не дата — не рядок руху)."""
        if isinstance(value, datetime):
            return value.date().isoformat()
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            # Серійний номер дати Excel (система 1900) з XLS.
            if 20000 < value < 80000:
                return (date(1899, 12, 30) + timedelta(days=int(value))).isoformat()
            return ''
        text = str(value or '').strip().split(' ')[0]
        for fmt in ('%d.%m.%Y', '%d.%m.%y', '%Y-%m-%d', '%d/%m/%Y'):
            try:
                return datetime.strptime(text, fmt).date().isoformat()
            except ValueError:
                continue
        return ''
