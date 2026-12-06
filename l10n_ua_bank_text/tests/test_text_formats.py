"""CSV з полями в лапках, XLS/XLSX і колонка валюти (#787, епік #568)."""

import base64

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools.misc import file_open

DATA = 'l10n_ua_bank_text/tests/data/'


def _fixture(name):
    with file_open(DATA + name, 'rb') as f:
        return f.read()


@tagged('post_install', '-at_install')
class TestTextFormats(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.eur = cls.env.ref('base.EUR')
        cls.eur.active = True
        cls.journal = cls.env['account.journal'].create({
            'name': 'EUR Text Bank', 'type': 'bank', 'code': 'TXEU',
            'currency_id': cls.eur.id})
        cls.config = cls.env['l10n_ua.bank.sync.config'].create({
            'name': 'CSV EUR', 'provider': 'text',
            'journal_id': cls.journal.id,
            'text_delimiter': 'semicolon', 'text_encoding': 'utf-8',
            'text_skip_rows': 1, 'text_date_format': '%d.%m.%Y',
            'text_col_date': 0, 'text_col_docid': 1,
            'text_col_debit': 2, 'text_col_credit': 3,
            'text_col_partner': 4, 'text_col_account': 5,
            'text_col_edrpou': 6, 'text_col_purpose': 7,
            'text_col_currency': 8,
        })

    def _parse_file(self, name):
        payload = self.config._file_to_payload(_fixture(name), name)
        return self.config._parse_transactions(payload)

    def test_csv_quoted_fields_keep_columns(self):
        txs = self._parse_file('statement_quoted.csv')
        self.assertEqual(len(txs), 2)
        credit, debit = txs
        self.assertEqual(credit['id'], '101')
        self.assertEqual(credit['date'], '2026-06-01')
        self.assertAlmostEqual(credit['amount'], 2500.50, places=2)
        self.assertEqual(credit['partner_name'], 'ТОВ "Постачальник"')
        self.assertEqual(credit['partner_iban'], 'UA213223130000026007233566001')
        self.assertEqual(credit['partner_edrpou'], '12345678')
        self.assertEqual(credit['description'], 'оплата за товар; рах. №5, без ПДВ')
        self.assertAlmostEqual(debit['amount'], -100.11, places=2)
        self.assertEqual(debit['description'], 'комісія, РКО')

    def test_xlsx_same_as_csv(self):
        self.assertEqual(self._parse_file('statement.xlsx'),
                         self._parse_file('statement_quoted.csv'))

    def test_xls_same_as_csv(self):
        self.assertEqual(self._parse_file('statement.xls'),
                         self._parse_file('statement_quoted.csv'))

    def test_currency_mismatch_names_row(self):
        text = ('шапка\n'
                '01.06.2026;1;;10.00;А;;;п1;EUR\n'
                '02.06.2026;2;;20.00;Б;;;п2;USD\n')
        with self.assertRaises(UserError) as ctx:
            self.config._parse_transactions({'text': text})
        self.assertIn('Рядок 3:', str(ctx.exception))
        self.assertIn('USD', str(ctx.exception))

    def test_unclosed_quote_names_row(self):
        # Незакрита лапка не має мовчки «з'їдати» решту файлу.
        text = ('h\n'
                '01.06.2026;1;;10.00;"ТОВ Ромашка;;;оплата;EUR\n'
                '02.06.2026;2;;20.00;Б;;;п2;EUR\n'
                '03.06.2026;3;;30.00;В;;;п3;EUR\n')
        with self.assertRaises(UserError) as ctx:
            self.config._parse_transactions({'text': text})
        self.assertIn('Рядок 2:', str(ctx.exception))
        self.assertIn('незакрита лапка', str(ctx.exception))

    def test_unclosed_quote_row_number_after_blank_lines(self):
        text = ('h\n'
                '01.06.2026;1;;10.00;А;;;п1;EUR\r\n'
                '\r\n'
                '02.06.2026;2;;20.00;"Б;;;п2;EUR\r\n')
        with self.assertRaises(UserError) as ctx:
            self.config._parse_transactions({'text': text})
        self.assertIn('Рядок 4:', str(ctx.exception))

    def test_unclosed_quote_last_line_without_newline(self):
        # #794: незакрита лапка в останньому рядку без \n — та сама помилка.
        text = ('h\n'
                '01.06.2026;1;;10.00;А;;;п1;EUR\n'
                '02.06.2026;2;;20.00;"Б;;;п2;EUR')
        with self.assertRaises(UserError) as ctx:
            self.config._parse_transactions({'text': text})
        self.assertIn('Рядок 3:', str(ctx.exception))
        self.assertIn('незакрита лапка', str(ctx.exception))

    def test_last_line_without_newline_imports(self):
        # Файл без кінцевого \n і без помилок імпортується повністю.
        text = ('h\n'
                '01.06.2026;1;;10.00;А;;;п1;EUR\n'
                '02.06.2026;2;;20.00;"Б";;;"п2";EUR')
        self.assertEqual(len(self.config._parse_transactions({'text': text})), 2)

    def test_currency_numeric_code_and_case(self):
        text = ('шапка\n'
                '01.06.2026;1;;10.00;А;;;п1;978\n'
                '02.06.2026;2;;20.00;Б;;;п2;eur\n')
        txs = self.config._parse_transactions({'text': text})
        self.assertEqual(len(txs), 2)

    def test_currency_column_off_by_default(self):
        self.config.text_col_currency = -1
        text = 'шапка\n01.06.2026;1;;10.00;А;;;п1;USD\n'
        self.assertEqual(len(self.config._parse_transactions({'text': text})), 1)

    def test_wizard_xlsx_and_dedup(self):
        data = base64.b64encode(_fixture('statement.xlsx')).decode()
        wiz = self.env['l10n_ua.bank.statement.import'].create({
            'config_id': self.config.id, 'statement_file': data,
            'file_name': 'statement.xlsx'})
        action = wiz.action_import()
        st = self.env['account.bank.statement'].browse(action['res_id'])
        self.assertEqual(action['res_model'], 'account.bank.statement')
        self.assertEqual(len(st.line_ids), 2)
        # Повторний імпорт того самого файлу — нових рядків немає.
        wiz2 = self.env['l10n_ua.bank.statement.import'].create({
            'config_id': self.config.id, 'statement_file': data,
            'file_name': 'statement.xlsx'})
        action2 = wiz2.action_import()
        self.assertEqual(action2['res_model'], 'l10n_ua.bank.sync.job')
        self.assertEqual(self.env['account.bank.statement.line'].search_count(
            [('journal_id', '=', self.journal.id)]), 2)
