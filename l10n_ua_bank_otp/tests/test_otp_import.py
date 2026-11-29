"""Імпорт виписки ОТП Банку (Click OTPay, XLS / XLSX) — #719.

Зразки синтетичні: розкладка — за настановою Click OTPay (назви колонок),
реальних виписок у репозиторії немає.
"""

import base64
import io
from datetime import datetime
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

try:
    import openpyxl
except ImportError:  # pragma: no cover
    openpyxl = None
try:
    import xlwt
except ImportError:  # pragma: no cover
    xlwt = None
try:
    import xlrd
except ImportError:  # pragma: no cover
    xlrd = None


def make_iban(bban):
    """Український IBAN з правильними контрольними цифрами (UA = 30 10)."""
    check = 98 - int(bban + '301000') % 97
    return 'UA%02d%s' % (check, bban)


IBAN_UAH = make_iban('3223130000026007233566001')
IBAN_USD = make_iban('3223130000026006233566002')
IBAN_OTHER = make_iban('3223130000026009233566003')
IBAN_CORR = make_iban('3052990000026007891234567')

HEADER = ['Дата операції', '№ документа', 'Дебет', 'Кредит', 'Кореспондент',
          'ЄДРПОУ кореспондента', 'Рахунок кореспондента',
          'Призначення платежу']


def statement_rows(iban=IBAN_UAH, header=HEADER):
    return [
        ['АТ «ОТП БАНК»', '', '', ''],
        ['Виписка за період 03.11.2026 – 04.11.2026'],
        ['Рахунок:', iban, 'UAH'],
        ['Вхідний залишок', '', 1000.0],
        header,
        ['03.11.2026', 15, 250.5, '', 'ТОВ «Постачальник»', 1234567,
         IBAN_CORR, 'Оплата за товар згідно рах. 15'],
        ['03.11.2026 14:10', '7', '', '1 200,00', 'ТОВ «Покупець»',
         '14360570', IBAN_CORR, 'Оплата за послуги'],
        ['04.11.2026', '', 12.0, '', 'АТ «ОТП БАНК»', '21685166', '',
         'Комісія за РКО'],
        ['04.11.2026', '', 12.0, '', 'АТ «ОТП БАНК»', '21685166', '',
         'Комісія за РКО'],
        ['04.11.2026', '9', '', '', 'Нульовий рух', '', '', ''],
        ['Обороти', '', 274.5, 1200.0],
        ['Вихідний залишок', '', 1925.5],
    ]


TWO_ACCOUNTS = statement_rows() + [
    [],
    ['Рахунок:', IBAN_OTHER, 'UAH'],
    ['Вхідний залишок', '', 50.0],
    HEADER,
    ['04.11.2026', '3', '', 999.0, 'ТОВ «Інший»', '11111111', IBAN_CORR,
     'Не наш рахунок'],
    ['Вихідний залишок', '', 1049.0],
]


@tagged('post_install', '-at_install')
class TestOtpImport(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.uah = cls.env.ref('base.UAH')
        cls.usd = cls.env.ref('base.USD')
        (cls.uah | cls.usd).active = True
        owner = cls.env.company.partner_id
        cls.journal = cls._journal('OTP UAH', 'OTPU', IBAN_UAH, cls.uah, owner)
        cls.journal_usd = cls._journal('OTP USD', 'OTPD', IBAN_USD, cls.usd, owner)
        cls.config = cls._config(cls.journal)
        cls.config_usd = cls._config(cls.journal_usd)

    @classmethod
    def _journal(cls, name, code, iban, currency, owner):
        account = cls.env['res.partner.bank'].create({
            'acc_number': iban, 'partner_id': owner.id,
        })
        return cls.env['account.journal'].create({
            'name': name, 'type': 'bank', 'code': code,
            'currency_id': currency.id, 'bank_account_id': account.id,
        })

    @classmethod
    def _config(cls, journal):
        return cls.env['l10n_ua.bank.sync.config'].create({
            'name': journal.name, 'provider': 'otp', 'journal_id': journal.id,
        })

    def _rows(self, rows):
        return patch.object(
            self.env.registry['l10n_ua.bank.sync.config'], '_otp_rows',
            return_value=rows)

    def _parse(self, rows, config=None):
        with self._rows(rows):
            return (config or self.config)._otp_statement({'otp_file_b64': 'x'})

    def _import(self, rows, config=None):
        config = config or self.config
        with self._rows(rows):
            return self.env['l10n_ua.bank.statement.import'].create({
                'config_id': config.id,
                'statement_file': base64.b64encode(b'x'),
                'file_name': 'vypyska.xls',
            }).action_import()

    # --- розбір -----------------------------------------------------------

    def test_provider_is_file(self):
        self.assertEqual(self.config.exchange_type, 'file')
        with self.assertRaises(UserError):
            self.config._fetch_from_bank(None, None)

    def test_fields(self):
        """К2: дата, сума Дт/Кт, контрагент, IBAN, ЄДРПОУ, призначення, №."""
        txs = self._parse(statement_rows())['transactions']
        self.assertEqual(len(txs), 4)
        debit, credit = txs[0], txs[1]
        self.assertEqual(debit['date'], '2026-11-03')
        self.assertAlmostEqual(debit['amount'], -250.5)
        self.assertEqual(debit['doc_no'], '15')
        self.assertEqual(debit['partner_name'], 'ТОВ «Постачальник»')
        self.assertEqual(debit['partner_edrpou'], '01234567')
        self.assertEqual(debit['partner_iban'], IBAN_CORR)
        self.assertEqual(debit['description'], 'Оплата за товар згідно рах. 15')
        self.assertEqual(credit['date'], '2026-11-03')
        self.assertAlmostEqual(credit['amount'], 1200.0)
        self.assertEqual(credit['doc_no'], '7')

    def test_text_amount_formats(self):
        """Тисячі з крапкою, пробіли, суфікс валюти, прочерк — розбираються."""
        rows = statement_rows()[:5] + [
            ['05.11.2026', '31', '1.234,56', '—', 'А', '', '', 'x'],
            ['05.11.2026', '32', '', '500,00 грн', 'Б', '', '', 'y'],
            ['05.11.2026', '33', '', 'UAH 1 000.5', 'В', '', '', 'z'],
            ['05.11.2026', '34', '1,234.50', '', 'Г', '', '', 'w'],
        ]
        amounts = [t['amount'] for t in self._parse(rows)['transactions']]
        self.assertEqual(amounts, [-1234.56, 500.0, 1000.5, -1234.5])
        amount = self.env['l10n_ua.bank.sync.config']._otp_amount
        self.assertEqual(amount('1 234 567,89'), 1234567.89)
        self.assertEqual(amount('1.234.567'), 1234567.0)
        self.assertIsNone(amount('-'))
        self.assertIsNone(amount('н/д'))

    def test_unparsed_amount_rejected(self):
        """Непорожня нерозібрана сума — UserError з рядком і №, не пропуск."""
        for debit, credit in (('12 грн 50 коп', ''), ('', 'сто')):
            rows = statement_rows()[:5] + [
                ['05.11.2026', '31', debit, credit, 'А', '', '', 'x']]
            with self.assertRaisesRegex(UserError, r'Рядок 6.*31.*не вдалося'):
                self._parse(rows)

    def test_duplicate_rows_in_file_get_distinct_ids(self):
        txs = self._parse(statement_rows())['transactions']
        ids = [t['id'] for t in txs]
        self.assertEqual(len(set(ids)), len(ids))
        self.assertEqual(ids[3], ids[2] + '#2')

    def test_balances(self):
        result = self._parse(statement_rows())
        self.assertEqual(result['balances'], (1000.0, 1925.5))

    def test_multi_account_file_takes_journal_rows(self):
        result = self._parse(TWO_ACCOUNTS)
        self.assertEqual(len(result['transactions']), 4)
        self.assertNotIn('Не наш рахунок',
                         [t['description'] for t in result['transactions']])
        self.assertEqual(result['balances'], (1000.0, 1925.5))

    def test_account_column(self):
        header = HEADER + ['Рахунок']
        rows = [header,
                ['03.11.2026', '1', '', 10.0, 'A', '', '', 'наш', IBAN_UAH],
                ['03.11.2026', '2', '', 20.0, 'B', '', '', 'чужий', IBAN_OTHER]]
        result = self._parse(rows)
        self.assertEqual([t['description'] for t in result['transactions']],
                         ['наш'])
        self.assertEqual(result['balances'], (None, None))

    def test_other_account_rejected(self):
        """К5: файл іншого рахунку — зрозуміла помилка."""
        with self.assertRaisesRegex(UserError, 'не для цього рахунку'):
            self._parse(statement_rows(IBAN_OTHER))

    def test_not_otp_file_rejected(self):
        with self.assertRaisesRegex(UserError, 'не знайдено шапку'):
            self._parse([['Дата', 'Сума', 'Опис'], ['03.11.2026', 5, 'x']])
        with self.assertRaisesRegex(UserError, 'XLS або XLSX'):
            self.config._otp_statement({
                'otp_file_b64': base64.b64encode(b'date;amount\n').decode()})

    def test_file_without_account_rejected(self):
        with self.assertRaisesRegex(UserError, 'не знайдено рахунку'):
            self._parse([HEADER, ['03.11.2026', '1', '', 10.0, 'A', '', '', 'x']])

    def test_journal_without_iban_rejected(self):
        journal = self.env['account.journal'].create({
            'name': 'No IBAN', 'type': 'bank', 'code': 'OTPN'})
        with self.assertRaisesRegex(UserError, 'не вказано рахунок'):
            self._parse(statement_rows(), self._config(journal))

    def test_currency(self):
        """К3: валютний рахунок — у валюті журналу; чужа валюта — помилка."""
        header = HEADER + ['Валюта']
        usd_rows = [['Рахунок:', IBAN_USD], header,
                    ['03.11.2026', '1', '', 100.0, 'A', '', '', 'x', '840']]
        txs = self._parse(usd_rows, self.config_usd)['transactions']
        self.assertEqual(len(txs), 1)
        self.assertNotIn('currency', txs[0])
        usd_in_uah = [['Рахунок:', IBAN_UAH], header,
                      ['03.11.2026', '1', '', 100.0, 'A', '', '', 'x', 'USD']]
        with self.assertRaisesRegex(UserError, 'Валюта виписки USD'):
            self._parse(usd_in_uah)
        uah_rows = [['Рахунок:', IBAN_UAH], header,
                    ['03.11.2026', '1', '', 100.0, 'A', '', '', 'x', 'грн']]
        self.assertEqual(len(self._parse(uah_rows)['transactions']), 1)

    # --- імпорт -----------------------------------------------------------

    def test_import_and_reimport(self):
        """К1 + К4: виписка в журналі, повторний імпорт не дублює рядки."""
        action = self._import(statement_rows())
        statement = self.env['account.bank.statement'].browse(action['res_id'])
        self.assertEqual(statement.journal_id, self.journal)
        self.assertEqual(len(statement.line_ids), 4)
        self.assertTrue(statement.l10n_ua_balance_verified)
        self.assertTrue(statement.l10n_ua_balance_ok)
        self.assertEqual(statement.l10n_ua_source_type, 'file')
        line = statement.line_ids.filtered(lambda l: l.amount == 1200.0)
        self.assertEqual(line.ref, '7')
        self.assertEqual(line.account_number, IBAN_CORR)
        self.assertEqual(line.partner_name, 'ТОВ «Покупець»')
        self.assertEqual(line.currency_id, self.uah)

        Line = self.env['account.bank.statement.line']
        domain = [('journal_id', '=', self.journal.id)]
        self.assertEqual(Line.search_count(domain), 4)
        self._import(TWO_ACCOUNTS)
        self.assertEqual(Line.search_count(domain), 4)

    def test_partner_matched_by_edrpou(self):
        partner = self.env['res.partner'].create({
            'name': 'Покупець', 'is_company': True, 'edrpou': '14360570'})
        action = self._import(statement_rows())
        statement = self.env['account.bank.statement'].browse(action['res_id'])
        line = statement.line_ids.filtered(lambda l: l.amount == 1200.0)
        self.assertEqual(line.partner_id, partner)

    # --- справжні файли ----------------------------------------------------

    def test_xlsx_file(self):
        if openpyxl is None:
            self.skipTest('openpyxl not installed')
        wb = openpyxl.Workbook()
        for row in statement_rows():
            wb.active.append([datetime(2026, 11, 3) if v == '03.11.2026' else v
                              for v in row])
        bio = io.BytesIO()
        wb.save(bio)
        result = self.config._otp_statement(
            self.config._file_to_payload(bio.getvalue(), 'v.xlsx'))
        self.assertEqual(len(result['transactions']), 4)
        self.assertEqual(result['transactions'][0]['date'], '2026-11-03')
        self.assertEqual(result['balances'], (1000.0, 1925.5))

    def test_xls_file(self):
        if xlwt is None or xlrd is None:
            self.skipTest('xlwt/xlrd not installed')
        wb = xlwt.Workbook()
        sheet = wb.add_sheet('Виписка')
        date_style = xlwt.easyxf(num_format_str='DD.MM.YYYY')
        for r, row in enumerate(statement_rows()):
            for c, v in enumerate(row):
                if v == '03.11.2026':
                    sheet.write(r, c, datetime(2026, 11, 3), date_style)
                else:
                    sheet.write(r, c, v)
        bio = io.BytesIO()
        wb.save(bio)
        result = self.config._otp_statement(
            self.config._file_to_payload(bio.getvalue(), 'v.xls'))
        self.assertEqual(len(result['transactions']), 4)
        self.assertEqual(result['transactions'][0]['date'], '2026-11-03')
        self.assertEqual(result['transactions'][0]['partner_edrpou'], '01234567')
