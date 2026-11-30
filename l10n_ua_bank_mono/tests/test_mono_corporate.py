"""Corporate API mode of the monobank provider (mocked API)."""

from datetime import date, datetime
from unittest.mock import MagicMock, patch

import pytz

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

MODULE = 'odoo.addons.l10n_ua_bank_mono.models.l10n_ua_bank_mono_config'
OWN_IBAN = 'UA213223130000026007233566001'
USD_IBAN = 'UA293220010000026002700000002'
KYIV = pytz.timezone('Europe/Kyiv')


def _kyiv(*args):
    """Kyiv wall-clock datetime (pytz zones need localize(), not tzinfo=)."""
    return KYIV.localize(datetime(*args))


def _response(status=200, json_data=None, headers=None):
    resp = MagicMock()
    resp.status_code = status
    resp.text = str(json_data)
    resp.json.return_value = json_data
    resp.headers = headers or {}
    return resp


def _statement_calls(get):
    """The statement requests among the mocked calls (the balances one is
    made after them)."""
    return [c for c in get.call_args_list if '/ext/v1/statement/' in c.args[0]]


def _item(n, ts, **extra):
    vals = {'id': f'op-{n}', 'time': ts, 'amount': 10000,
            'description': f'Операція {n}', 'status': 'DONE'}
    vals.update(extra)
    return vals


@tagged('post_install', '-at_install')
class TestMonoCorporate(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        bank_account = cls.env['res.partner.bank'].create({
            'acc_number': OWN_IBAN, 'partner_id': cls.env.company.partner_id.id})
        uah = cls.env.ref('base.UAH')
        uah.active = True
        cls.journal = cls.env['account.journal'].create({
            'name': 'mono corp', 'type': 'bank', 'code': 'MNC',
            'bank_account_id': bank_account.id, 'currency_id': uah.id,
            'company_id': cls.env.company.id})
        cls.config = cls.env['l10n_ua.bank.sync.config'].create({
            'name': 'mono corp', 'provider': 'mono',
            'mono_api_type': 'corporate', 'mono_api_token': 'corp-token',
            'journal_id': cls.journal.id,
        })

    def test_personal_is_the_default(self):
        config = self.env['l10n_ua.bank.sync.config'].create({
            'name': 'mono personal', 'provider': 'mono',
            'journal_id': self.journal.id})
        self.assertEqual(config.mono_api_type, 'personal')

    def test_statement_goes_to_corporate_api_with_journal_iban(self):
        with patch(f'{MODULE}.requests.get',
                   return_value=_response(json_data=[])) as get:
            self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 7))
        call = _statement_calls(get)[-1]
        url = call.args[0]
        self.assertTrue(url.startswith(
            f'https://corp-api.monobank.ua/ext/v1/statement/{OWN_IBAN}/'))
        self.assertEqual(call.kwargs['headers']['x-token'], 'corp-token')
        # Without an explicit limit the API returns only 10 operations.
        self.assertEqual(call.kwargs['params'], {'limit': 500})

    def test_period_bounds_are_kyiv_days(self):
        with patch(f'{MODULE}.requests.get', return_value=_response(json_data=[])):
            raw = self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 7))
        self.assertEqual(
            raw['from_ts'],
            int(_kyiv(2026, 9, 1).timestamp()))
        self.assertEqual(
            raw['to_ts'],
            int(_kyiv(2026, 9, 7, 23, 59, 59).timestamp()))

    def test_statement_is_read_past_one_page(self):
        start = int(_kyiv(2026, 9, 1).timestamp())
        first = [_item(n, start + n) for n in range(500)]
        # The next page starts at the second of the last one received, so
        # that one comes again and must not be counted twice.
        second = [_item(499, start + 499)] + [
            _item(n, start + n) for n in range(500, 520)]
        with patch(f'{MODULE}.requests.get', side_effect=[
                _response(json_data=[]),    # accounts, for the currency check
                _response(json_data=first), _response(json_data=second),
                _response(json_data=[])]) as get:
            raw = self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 7))
        calls = _statement_calls(get)
        self.assertEqual(len(calls), 2)
        self.assertIn(f'/{start + 499}/', calls[1].args[0])
        self.assertEqual(len(raw['response']), 520)

    def test_only_done_operations_are_imported(self):
        ts = int(_kyiv(2026, 9, 2, 12).timestamp())
        raw = {'api_type': 'corp_statement', 'response': [
            _item(1, ts),
            _item(2, ts, status='PENDING'),
            _item(3, ts, status='DECLINED'),
        ]}
        transactions = self.config._parse_transactions(raw)
        self.assertEqual([t['id'] for t in transactions], ['op-1'])
        self.assertEqual(transactions[0]['amount'], 100.0)

    def test_booking_date_is_the_kyiv_day_of_completion(self):
        # 00:30 in Kyiv is still the previous day in UTC.
        created = int(_kyiv(2026, 9, 2, 20).timestamp())
        completed = int(_kyiv(2026, 9, 3, 0, 30).timestamp())
        raw = {'api_type': 'corp_statement', 'response': [
            _item(1, created, completedTime=completed, amount=-5050,
                  counterName='ТОВ Приклад', counterEdrpou='21133352',
                  counterIban='UA293220010000026000000000001')]}
        trans = self.config._parse_transactions(raw)[0]
        self.assertEqual(trans['date'], '2026-09-03')
        self.assertEqual(trans['amount'], -50.5)
        self.assertEqual(trans['partner_edrpou'], '21133352')

    def test_short_rate_limit_is_waited_out(self):
        """A statement takes several calls; a short wait must not fail it."""
        limited = _response(429, {'errorCode': 'TOO_MANY'},
                            headers={'x-rate-limit-retry-after-seconds': '17'})
        with patch(f'{MODULE}.sleep') as sleep, \
                patch(f'{MODULE}.requests.get', side_effect=[
                    _response(json_data=[]), limited, _response(json_data=[]),
                    _response(json_data=[])]) as get:
            self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 7))
        sleep.assert_called_once_with(17)
        self.assertEqual(len(_statement_calls(get)), 2)

    def test_long_rate_limit_names_the_wait(self):
        with patch(f'{MODULE}.sleep') as sleep, \
                patch(f'{MODULE}.requests.get', return_value=_response(
                    429, {'errorCode': 'TOO_MANY'},
                    headers={'x-rate-limit-retry-after-seconds': '600'})):
            with self.assertRaisesRegex(UserError, '600'):
                self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 7))
        sleep.assert_not_called()

    def test_personal_account_id_is_not_sent_as_iban(self):
        """Left over from the personal API before the switch."""
        self.config.mono_account_id = 'kKGVoZuHWzqVoZuH'
        with patch(f'{MODULE}.requests.get') as get:
            with self.assertRaisesRegex(UserError, 'not an IBAN'):
                self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 7))
        get.assert_not_called()

    def test_api_error_description_is_shown(self):
        with patch(f'{MODULE}.requests.get', return_value=_response(
                403, {'errorCode': 'FORBIDDEN', 'errorDescription': 'Токен недійсний'})):
            with self.assertRaisesRegex(UserError, 'Токен недійсний'):
                self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 7))

    def test_connection_warns_when_journal_account_is_missing(self):
        with patch(f'{MODULE}.requests.get', return_value=_response(json_data=[
                {'iban': 'UA293220010000026002700000002', 'currency': 980,
                 'balance': 42.0}])):
            action = self.config.action_test_connection()
        self.assertEqual(action['params']['type'], 'warning')

        with patch(f'{MODULE}.requests.get', return_value=_response(json_data=[
                {'iban': OWN_IBAN, 'currency': 980, 'balance': 42.0}])) as get:
            action = self.config.action_test_connection()
        self.assertEqual(action['params']['type'], 'success')
        self.assertEqual(
            get.call_args.args[0], 'https://corp-api.monobank.ua/ext/v1/accounts')

    def test_personal_mode_keeps_personal_api(self):
        self.config.mono_api_type = 'personal'
        with patch(f'{MODULE}.requests.get', return_value=_response(
                json_data={'name': 'ФОП', 'accounts': []})) as get:
            self.config.action_test_connection()
        self.assertEqual(
            get.call_args.args[0], 'https://api.monobank.ua/personal/client-info')

    def test_pending_at_period_end_is_picked_up_by_the_next_period(self):
        """Created on the last day of one sync, booked on the first day of
        the next: the manual sync starts the next period the day after, so
        the query has to reach back to find it."""
        created = int(_kyiv(2026, 9, 7, 23).timestamp())
        booked = int(_kyiv(2026, 9, 8, 9).timestamp())
        item = _item(1, created, completedTime=booked)
        with patch(f'{MODULE}.requests.get',
                   return_value=_response(json_data=[item])) as get:
            raw = self.config._fetch_from_bank(date(2026, 9, 8), date(2026, 9, 14))
        query_from = int(_statement_calls(get)[-1].args[0].split('/')[-2])
        self.assertLessEqual(query_from, created)
        self.assertEqual(
            [t['id'] for t in self.config._parse_transactions(raw)], ['op-1'])

    def test_operation_booked_before_the_period_is_still_returned(self):
        """Booked on the day of the previous sync, after it ran: the manual
        sync starts the next period the day after, so no period ever covers
        that moment and the look-back is the operation's only way in. What
        was already imported is dropped by its id on import, not here."""
        booked = int(_kyiv(2026, 9, 7, 15).timestamp())
        with patch(f'{MODULE}.requests.get', return_value=_response(
                json_data=[_item(1, booked)])):
            raw = self.config._fetch_from_bank(date(2026, 9, 8), date(2026, 9, 14))
        transactions = self.config._parse_transactions(raw)
        self.assertEqual([t['id'] for t in transactions], ['op-1'])
        self.assertEqual(transactions[0]['date'], '2026-09-07')

    def test_operation_booked_after_the_period_is_left_to_a_later_one(self):
        created = int(_kyiv(2026, 9, 14, 23).timestamp())
        booked = int(_kyiv(2026, 9, 15, 9).timestamp())
        with patch(f'{MODULE}.requests.get', return_value=_response(
                json_data=[_item(1, created, completedTime=booked)])):
            raw = self.config._fetch_from_bank(date(2026, 9, 8), date(2026, 9, 14))
        self.assertEqual(self.config._parse_transactions(raw), [])

    def test_long_period_is_split_into_31_day_requests(self):
        with patch(f'{MODULE}.requests.get',
                   return_value=_response(json_data=[])) as get:
            self.config._fetch_from_bank(date(2026, 8, 1), date(2026, 8, 31))
        calls = _statement_calls(get)
        self.assertEqual(len(calls), 2)
        for call in calls:
            low, high = map(int, call.args[0].split('/')[-2:])
            self.assertLessEqual(high - low, 31 * 86400)

    def test_a_full_page_within_one_second_is_not_lost_quietly(self):
        ts = int(_kyiv(2026, 9, 2, 12).timestamp())
        page = [_item(n, ts) for n in range(500)]
        with patch(f'{MODULE}.requests.get', side_effect=[
                _response(json_data=[]),
                _response(json_data=page), _response(json_data=page)]):
            with self.assertRaisesRegex(UserError, 'one second'):
                self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 7))

    # --- balances, receipts, reversals (#352) ---------------------------------

    def _balances(self, opening_final=True, closing_final=True):
        """/ext/v1/accounts/{iban}/balances, shaped like the documented
        sample: a balance in currency units for each date."""
        return [
            {'date': '2026-08-31', 'balance': 1000.0, 'isFinal': opening_final},
            {'date': '2026-09-01', 'balance': 1100.0, 'isFinal': True},
            {'date': '2026-09-07', 'balance': 1075.5, 'isFinal': closing_final},
        ]

    def test_balances_are_asked_for_the_day_before_to_the_period_end(self):
        def fake_get(url, **kwargs):
            if url.endswith('/balances'):
                return _response(json_data=self._balances())
            return _response(json_data=[])
        with patch(f'{MODULE}.requests.get', side_effect=fake_get) as get:
            raw = self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 7))
        call = get.call_args_list[-1]
        self.assertEqual(
            call.args[0],
            f'https://corp-api.monobank.ua/ext/v1/accounts/{OWN_IBAN}/balances')
        self.assertEqual(call.kwargs['params'],
                         {'dateFrom': '2026-08-31', 'dateTo': '2026-09-07'})
        self.assertEqual(self.config._extract_balances(raw), (1000.0, 1075.5))

    def test_balance_not_final_is_not_verified(self):
        raw = {'api_type': 'corp_statement', 'response': [],
               'date_from': '2026-09-01', 'date_to': '2026-09-07',
               'balances': self._balances(closing_final=False)}
        self.assertEqual(self.config._extract_balances(raw), (None, None))
        raw['balances'] = self._balances(opening_final=False)
        self.assertEqual(self.config._extract_balances(raw), (None, None))

    def test_failed_balances_do_not_fail_the_statement(self):
        def fake_get(url, **kwargs):
            if url.endswith('/balances'):
                return _response(404, {'errorCode': 'NOT_FOUND'})
            return _response(json_data=[])
        with patch(f'{MODULE}.requests.get', side_effect=fake_get):
            raw = self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 7))
        self.assertEqual(self.config._extract_balances(raw), (None, None))

    def test_statement_with_final_balances_is_verified(self):
        """Including an operation booked before the period that the
        look-back brought in: it is already in the opening balance."""
        early = int(_kyiv(2026, 8, 30, 15).timestamp())
        inside = int(_kyiv(2026, 9, 3, 10).timestamp())
        raw = {
            'api_type': 'corp_statement',
            'from_ts': int(_kyiv(2026, 9, 1).timestamp()),
            'to_ts': int(_kyiv(2026, 9, 7, 23, 59, 59).timestamp()),
            'date_from': '2026-09-01', 'date_to': '2026-09-07',
            'balances': self._balances(),
            'response': [
                _item(1, early, amount=2500),
                _item(2, inside, amount=7550, receiptId='XXXX-XXXX-XXXX-XXXX',
                      externalReference='my-own-pretty-external-reference'),
            ]}
        opening, closing = self.config._extract_balances(raw)
        self.assertEqual((opening, closing), (975.0, 1075.5))
        job = self.env['l10n_ua.bank.sync.job'].create({
            'config_id': self.config.id,
            'date_from': '2026-09-01', 'date_to': '2026-09-07'})
        statement = job._create_native_statement(
            self.config._parse_transactions(raw), opening, closing)
        self.assertTrue(statement.l10n_ua_balance_verified)
        self.assertTrue(statement.l10n_ua_balance_ok)
        line = statement.line_ids.filtered(lambda l: l.l10n_ua_import_uid == 'op-2')
        self.assertEqual(line.l10n_ua_mono_receipt_id, 'XXXX-XXXX-XXXX-XXXX')
        self.assertEqual(line.l10n_ua_mono_external_ref,
                         'my-own-pretty-external-reference')

    def _overlap_raw(self, balances):
        early = int(_kyiv(2026, 8, 30, 15).timestamp())
        inside = int(_kyiv(2026, 9, 3, 10).timestamp())
        return {
            'api_type': 'corp_statement',
            'from_ts': int(_kyiv(2026, 9, 1).timestamp()),
            'to_ts': int(_kyiv(2026, 9, 7, 23, 59, 59).timestamp()),
            'date_from': '2026-09-01', 'date_to': '2026-09-07',
            'balances': balances,
            'response': [_item(1, early, amount=2500), _item(2, inside, amount=7550)]}

    def _import(self, raw, date_from, date_to):
        opening, closing = self.config._extract_balances(raw)
        job = self.env['l10n_ua.bank.sync.job'].create({
            'config_id': self.config.id, 'date_from': date_from, 'date_to': date_to})
        return job._create_native_statement(
            self.config._parse_transactions(raw), opening, closing)

    def test_overlapping_sync_is_still_verified(self):
        """The regular sync: the look-back brings back an operation the
        previous sync imported. It is skipped, and the statement is verified
        when the balances agree with every operation of the period."""
        first = self._import({'api_type': 'corp_statement', 'response': [
            _item(1, int(_kyiv(2026, 8, 30, 15).timestamp()),
                  amount=2500)]}, '2026-08-30', '2026-08-31')
        self.assertEqual(len(first.line_ids), 1)

        statement = self._import(self._overlap_raw(self._balances()),
                                 '2026-09-01', '2026-09-07')
        self.assertEqual(statement.line_ids.mapped('l10n_ua_import_uid'), ['op-2'])
        self.assertTrue(statement.l10n_ua_balance_verified)
        self.assertTrue(statement.l10n_ua_balance_ok)
        self.assertEqual(statement.balance_start, 1000.0)
        self.assertEqual(statement.balance_end_real, 1075.5)

    def test_overlapping_sync_with_a_gap_is_not_verified(self):
        self._import({'api_type': 'corp_statement', 'response': [
            _item(1, int(_kyiv(2026, 8, 30, 15).timestamp()),
                  amount=2500)]}, '2026-08-30', '2026-08-31')
        balances = self._balances()
        balances[-1]['balance'] = 1200.0    # an operation the bank did not return
        statement = self._import(self._overlap_raw(balances), '2026-09-01', '2026-09-07')
        self.assertFalse(statement.l10n_ua_balance_verified)
        self.assertEqual(statement.balance_end_real, 1200.0)

    def test_connection_matches_an_iban_written_with_spaces(self):
        spaced = ' '.join(OWN_IBAN[i:i + 4] for i in range(0, len(OWN_IBAN), 4))
        with patch(f'{MODULE}.requests.get', return_value=_response(json_data=[
                {'iban': spaced, 'currency': 980, 'balance': 42.0}])):
            action = self.config.action_test_connection()
        self.assertEqual(action['params']['type'], 'success')

    def test_reversal_is_marked_in_the_purpose(self):
        ts = int(_kyiv(2026, 9, 2, 12).timestamp())
        raw = {'api_type': 'corp_statement', 'response': [
            _item(1, ts, reverse=True), _item(2, ts, reverse=False)]}
        first, second = self.config._parse_transactions(raw)
        self.assertNotEqual(first['description'], 'Операція 1')
        self.assertIn('Операція 1', first['description'])
        self.assertEqual(second['description'], 'Операція 2')

    # --- account currency and repeated import (#719) --------------------------

    def test_account_in_another_currency_is_refused(self):
        """A USD account read into a UAH journal would book 100 dollars as
        100 hryvnias: refused before any statement request."""
        with patch(f'{MODULE}.requests.get', return_value=_response(json_data=[
                {'iban': OWN_IBAN, 'currency': 840, 'balance': 42.0}])) as get:
            with self.assertRaisesRegex(UserError, 'USD'):
                self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 7))
        self.assertEqual(_statement_calls(get), [])

    def test_connection_warns_on_another_currency(self):
        with patch(f'{MODULE}.requests.get', return_value=_response(json_data=[
                {'iban': OWN_IBAN, 'currency': '840', 'balance': 42.0}])):
            action = self.config.action_test_connection()
        self.assertEqual(action['params']['type'], 'warning')
        self.assertIn('USD', action['params']['message'])

    def test_usd_account_is_imported_into_a_usd_journal(self):
        usd = self.env.ref('base.USD')
        usd.active = True
        bank_account = self.env['res.partner.bank'].create({
            'acc_number': USD_IBAN, 'partner_id': self.env.company.partner_id.id})
        journal = self.env['account.journal'].create({
            'name': 'mono corp USD', 'type': 'bank', 'code': 'MNU',
            'bank_account_id': bank_account.id, 'currency_id': usd.id,
            'company_id': self.env.company.id})
        config = self.env['l10n_ua.bank.sync.config'].create({
            'name': 'mono corp USD', 'provider': 'mono',
            'mono_api_type': 'corporate', 'mono_api_token': 'corp-token',
            'journal_id': journal.id})
        ts = int(_kyiv(2026, 9, 2, 12).timestamp())

        def fake_get(url, **kwargs):
            if url.endswith('/ext/v1/accounts'):
                return _response(json_data=[
                    {'iban': OWN_IBAN, 'currency': 980, 'balance': 1.0},
                    {'iban': USD_IBAN, 'currency': 840, 'balance': 123.45}])
            if '/ext/v1/statement/' in url:
                self.assertIn(f'/statement/{USD_IBAN}/', url)
                return _response(json_data=[_item(1, ts, amount=12345)])
            return _response(json_data=[])

        with patch(f'{MODULE}.requests.get', side_effect=fake_get):
            raw = config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 7))
        job = self.env['l10n_ua.bank.sync.job'].create({
            'config_id': config.id,
            'date_from': '2026-09-01', 'date_to': '2026-09-07'})
        statement = job._create_native_statement(config._parse_transactions(raw))
        self.assertEqual(statement.line_ids.currency_id, usd)
        self.assertEqual(statement.line_ids.amount, 123.45)
        self.assertFalse(statement.line_ids.foreign_currency_id)

    def test_fetched_statement_lines_get_their_partner(self):
        """End to end, from the mocked corporate API to the statement lines:
        the counterparty is found by EDRPOU, else by IBAN; an unknown one
        leaves the line without a partner but keeps the name and IBAN."""
        by_edrpou = self.env['res.partner'].create({
            'name': 'ТОВ За кодом', 'is_company': True, 'edrpou': '21133352'})
        by_iban = self.env['res.partner'].create({
            'name': 'ФОП За рахунком', 'is_company': True})
        self.env['res.partner.bank'].create({
            'acc_number': 'UA053220010000026000000000002',
            'partner_id': by_iban.id})
        ts = int(_kyiv(2026, 9, 2, 12).timestamp())

        def fake_get(url, **kwargs):
            if url.endswith('/ext/v1/accounts'):
                return _response(json_data=[
                    {'iban': OWN_IBAN, 'currency': 980, 'balance': 1.0}])
            if '/ext/v1/statement/' in url:
                return _response(json_data=[
                    _item(1, ts, counterName='ТОВ За кодом',
                          counterEdrpou='21133352',
                          counterIban='UA293220010000026000000000001'),
                    _item(2, ts, counterName='ФОП За рахунком',
                          counterIban='UA053220010000026000000000002'),
                    _item(3, ts, counterName='Невідомий',
                          counterEdrpou='99999999',
                          counterIban='UA293220010000026000000000009')])
            return _response(json_data=[])

        with patch(f'{MODULE}.requests.get', side_effect=fake_get):
            raw = self.config._fetch_from_bank(date(2026, 9, 1), date(2026, 9, 7))
        job = self.env['l10n_ua.bank.sync.job'].create({
            'config_id': self.config.id,
            'date_from': '2026-09-01', 'date_to': '2026-09-07'})
        statement = job._create_native_statement(
            self.config._parse_transactions(raw))
        lines = {line.l10n_ua_import_uid: line for line in statement.line_ids}
        self.assertEqual(lines['op-1'].partner_id, by_edrpou)
        self.assertEqual(lines['op-2'].partner_id, by_iban)
        self.assertFalse(lines['op-3'].partner_id)
        self.assertEqual(lines['op-3'].partner_name, 'Невідомий')
        self.assertEqual(lines['op-3'].account_number,
                         'UA293220010000026000000000009')

    def test_repeated_import_of_the_same_statement_adds_nothing(self):
        raw = self._overlap_raw(self._balances())
        first = self._import(raw, '2026-09-01', '2026-09-07')
        self.assertEqual(len(first.line_ids), 2)
        second = self._import(raw, '2026-09-01', '2026-09-07')
        self.assertFalse(second)
        lines = self.env['account.bank.statement.line'].search([
            ('journal_id', '=', self.journal.id)])
        self.assertEqual(sorted(lines.mapped('l10n_ua_import_uid')), ['op-1', 'op-2'])
