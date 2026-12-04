"""Файловий канал профілю банку: формат береться з профілю (ADR 0017, #755)."""

from odoo.tests import Form, TransactionCase, tagged

SAMPLE = '\r\n'.join([
    'Номер|Дата|Сума|Контрагент|IBAN|ЄДРПОУ|Призначення',
    'D-1|2026-06-01|2500.50|ТОВ Постачальник|UA213223130000026007233566001|'
    '12345678|оплата за товар',
    'D-2|2026-06-03|-100.11|Банк||| комісія',
]) + '\r\n'

PROFILE_FORMAT = {
    'text_delimiter': 'pipe', 'text_encoding': 'utf-8',
    'text_skip_rows': 1, 'text_date_format': '%Y-%m-%d',
    'text_col_docid': 0, 'text_col_date': 1, 'text_col_amount': 2,
    'text_col_partner': 3, 'text_col_account': 4, 'text_col_edrpou': 5,
    'text_col_purpose': 6,
}


@tagged('post_install', '-at_install')
class TestTextProfile(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        bank = cls.env.ref('l10n_ua_account_base.bank_privatbank')
        cls.profile = cls.env['l10n_ua.bank.profile'].create(dict(
            PROFILE_FORMAT, name='Privat file', bank_id=bank.id,
            channel_file=True))
        cls.journal = cls.env['account.journal'].create({
            'name': 'Text Profile', 'type': 'bank', 'code': 'TXPR'})
        # Власний формат конфігу навмисно інший: має братися профіль.
        cls.config = cls.env['l10n_ua.bank.sync.config'].create({
            'name': 'Privat file', 'provider': 'text',
            'journal_id': cls.journal.id,
            'bank_profile_id': cls.profile.id, 'channel': 'file',
            'text_delimiter': 'semicolon', 'text_encoding': 'cp1251'})

    def test_channel_file_maps_to_text_provider(self):
        form = Form(self.env['l10n_ua.bank.sync.config'])
        form.name = 'X'
        form.journal_id = self.journal
        form.bank_profile_id = self.profile
        self.assertEqual(form.channel, 'file')
        self.assertEqual(form.provider, 'text')

    def test_format_from_profile(self):
        payload = self.config._file_to_payload(SAMPLE.encode('utf-8'))
        txs = self.config._parse_transactions(payload)
        self.assertEqual(len(txs), 2)
        self.assertEqual(txs[0]['id'], 'D-1')
        self.assertEqual(txs[0]['date'], '2026-06-01')
        self.assertAlmostEqual(txs[0]['amount'], 2500.50, places=2)
        self.assertEqual(txs[0]['partner_name'], 'ТОВ Постачальник')
        self.assertEqual(txs[1]['amount'], -100.11)

    def test_own_format_without_profile(self):
        self.config.write({'bank_profile_id': False, 'channel': False})
        txs = self.config._parse_transactions(
            {'text': 'шапка\r\n01.06.2026;1;;5.00;А;;;п\r\n'})
        self.assertEqual(txs, [])  # колонки конфігу за замовчуванням: сума -1
        self.config.write({'text_skip_rows': 1, 'text_col_credit': 3})
        txs = self.config._parse_transactions(
            {'text': 'шапка\r\n01.06.2026;1;;5.00;А;;;п\r\n'})
        self.assertEqual(len(txs), 1)


@tagged('post_install', '-at_install')
class TestTextProfileConfirmed(TransactionCase):
    """#788: непідтверджений формат профілю не розбирає файл навмання."""

    def test_unconfirmed_profile_stops_import(self):
        from odoo.exceptions import UserError
        bank = self.env.ref('l10n_ua_account_base.bank_privatbank')
        profile = self.env['l10n_ua.bank.profile'].create(dict(
            PROFILE_FORMAT, name='Unconfirmed', bank_id=bank.id, channel_file=True,
            text_format_confirmed=False, text_format_missing='Потрібен зразок.'))
        journal = self.env['account.journal'].create({'name': 'Unconf', 'type': 'bank', 'code': 'TXUC'})
        config = self.env['l10n_ua.bank.sync.config'].create({
            'name': 'Unconfirmed', 'provider': 'text', 'journal_id': journal.id,
            'bank_profile_id': profile.id, 'channel': 'file'})
        with self.assertRaisesRegex(UserError, 'Потрібен зразок'):
            config._file_to_payload(SAMPLE.encode('utf-8'))
        # власний формат конфігу (без профілю) працює як раніше
        config.write({'bank_profile_id': False, 'channel': False, **PROFILE_FORMAT})
        self.assertEqual(len(config._parse_transactions(config._file_to_payload(SAMPLE.encode('utf-8')))), 2)
