"""Тести провайдера Укрексімбанку (мок сервісного API, специфікація v1.1)."""
import json
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

MODULE = 'odoo.addons.l10n_ua_bank_exim.models.l10n_ua_bank_exim_config'
API = 'https://api.example.test/exim'
OWN_IBAN = 'UA823223130000000002600123456'
OTHER_IBAN = 'UA793209840000026008210999999'


def _resp(data, status=200):
    resp = MagicMock(status_code=status)
    resp.json.return_value = data
    resp.text = json.dumps(data, ensure_ascii=False)
    return resp


def _ms(delta):
    return int((datetime.utcnow() + delta).timestamp() * 1000)


def _auth(access='acc-1', refresh='ref-1', access_in=timedelta(hours=1)):
    return _resp({
        'response_type': 'ok', 'access_token': access, 'token_type': 'Bearer',
        'access_expires_in': _ms(access_in), 'refresh_token': refresh,
        'refresh_expires_in': _ms(timedelta(days=1)),
    })


def _process(resp_data, ok=True, **extra):
    body = {
        'apiMethod': 'X', 'apiReqType': 'Y', 'msgDateTime': '16.12.2026 10:00:00',
        'fullResult': 'true' if ok else 0, 'fullMsgText': None,
        'fullErrText': None if ok else 'Отримання інформації неможливо!',
        'respData': resp_data,
    }
    body.update(extra)
    return _resp(body)


def _doc(doc_id, amount, op, **extra):
    doc = {
        'id': doc_id, 'balanceDate': '17.01.2026', 'documentNo': str(doc_id),
        'documentDate': '16.01.2026',
        'identifycodeDb': '11111111', 'ibanDb': OWN_IBAN if op == 0 else OTHER_IBAN,
        'nameDb': 'ТОВ Ми' if op == 0 else 'ТОВ Платник',
        'bankDb': 322313, 'bankDbName': "АТ 'Укрексімбанк'",
        'identifycodeCr': '22222222', 'ibanCr': OTHER_IBAN if op == 0 else OWN_IBAN,
        'nameCr': 'ТОВ Отримувач' if op == 0 else 'ТОВ Ми',
        'bankCr': 320984, 'bankCrName': "АТ 'ПРОКРЕДИТ БАНК'",
        'amount': amount, 'currencyId': 980, 'platpurpose': 'Оплата %s' % doc_id,
        'operationTypeId': op,
    }
    doc.update(extra)
    return doc


def _page(docs, page=0, pages=1):
    return _process({
        'allPageCount': pages, 'allDocumentCount': len(docs),
        'nextPageId': page + 1, 'currentPageId': page, 'documents': docs})


@tagged('post_install', '-at_install')
class TestExim(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        uah = cls.env.ref('base.UAH')
        uah.active = True
        account = cls.env['res.partner.bank'].create({
            'acc_number': OWN_IBAN, 'partner_id': cls.env.company.partner_id.id})
        cls.journal = cls.env['account.journal'].create({
            'name': 'Укрексімбанк', 'type': 'bank', 'code': 'EXM',
            'bank_account_id': account.id, 'currency_id': uah.id})
        cls.config = cls.env['l10n_ua.bank.sync.config'].create({
            'name': 'Укрексімбанк', 'provider': 'exim', 'journal_id': cls.journal.id,
            'exim_api_url': API + '/', 'exim_login': 'partner1',
            'exim_password': 'secret'})

    def _patch(self, *responses):
        return patch('%s.requests.post' % MODULE, side_effect=list(responses))

    @staticmethod
    def _body(call):
        return json.loads(call.kwargs['data'].decode('utf-8'))

    # --- авторизація -------------------------------------------------------
    def test_login_and_token_cache(self):
        with self._patch(_auth(), _process({'clientName': 'ТОВ Ми'}),
                         _process([])) as post:
            self.config._exim_process('INFO', 'APIDealInfo')
            self.config._exim_process('ACCOUNT', 'InfoCommon', {'accountStan': 1})
        login, first, second = post.call_args_list
        self.assertEqual(login.args[0], API + '/auth/login')
        self.assertEqual(self._body(login), {'user': 'partner1', 'password': 'secret'})
        self.assertEqual(first.args[0], API + '/partner/process')
        self.assertEqual(first.kwargs['headers']['Authorization'], 'Bearer acc-1')
        body = self._body(first)
        self.assertEqual((body['apiMethod'], body['apiReqType']), ('INFO', 'APIDealInfo'))
        self.assertTrue(body['reqExtID'])
        # Другий запит — з тим самим токеном, без повторного входу.
        self.assertEqual(second.kwargs['headers']['Authorization'], 'Bearer acc-1')
        self.assertEqual(self._body(second)['reqParams'], {'accountStan': 1})
        expires = self.config.sudo().exim_access_expires
        self.assertGreater(expires, fields.Datetime.now() + timedelta(minutes=50))

    def test_expired_access_uses_refresh(self):
        with self._patch(_auth(access_in=timedelta(seconds=-10))):
            self.config._exim_token()
        with self._patch(_auth('acc-2', 'ref-2')) as post:
            self.assertEqual(self.config._exim_token(), 'acc-2')
        self.assertEqual(post.call_args.args[0], API + '/auth/refresh')
        self.assertEqual(self._body(post.call_args), {'refresh_token': 'ref-1'})
        self.assertEqual(self.config.sudo().exim_refresh_token, 'ref-2')

    def test_rejected_refresh_falls_back_to_login(self):
        with self._patch(_auth(access_in=timedelta(seconds=-10))):
            self.config._exim_token()
        rejected = _resp({'response_type': 'error', 'error_description': 'expired'})
        with self._patch(rejected, _auth('acc-3')) as post:
            self.assertEqual(self.config._exim_token(), 'acc-3')
        self.assertEqual(post.call_args.args[0], API + '/auth/login')

    def test_login_error(self):
        bad = _resp({'response_type': 'error', 'error_description': 'Неправильний логін/пароль'})
        with self._patch(bad), self.assertRaisesRegex(UserError, 'Неправильний логін'):
            self.config._exim_token()

    def test_401_relogin_once(self):
        with self._patch(_auth(), _resp({'error': 'unauthorized'}, 401), _auth('acc-2'),
                         _process({'ok': 1})) as post:
            self.assertEqual(self.config._exim_process('INFO', 'APIDealInfo'), {'ok': 1})
        self.assertEqual(post.call_args.kwargs['headers']['Authorization'], 'Bearer acc-2')

    def test_requires_https_address(self):
        self.config.exim_api_url = 'http://insecure'
        with self.assertRaisesRegex(UserError, 'https'):
            self.config._exim_token()

    # --- запити даних --------------------------------------------------------
    def test_process_error(self):
        with self._patch(_auth(), _process(None, ok=False,
                         fullMsgText='Не знайдено діючого підключення до API банку')):
            with self.assertRaisesRegex(UserError, 'Не знайдено діючого підключення'):
                self.config._exim_process('INFO', 'RateCurrency')
        # Помилка валідації: fullResult 1, але з текстом помилки.
        with self._patch(_resp({'fullResult': 1, 'fullErrText': 'Отримання інформації неможливо!'})):
            with self.assertRaisesRegex(UserError, 'неможливо'):
                self.config._exim_process('INFO', 'RateCurrency')

    def test_resp_data_as_string(self):
        with self._patch(_auth(), _process(json.dumps([{'accountNo': OWN_IBAN}]))):
            self.assertEqual(self.config._exim_list_accounts(), [{'accountNo': OWN_IBAN}])

    def test_fetch_pages(self):
        with self._patch(_auth(), _page([_doc(1, 571776, 0)], 0, 2),
                         _page([_doc(2, 100, 1)], 1, 2)) as post:
            raw = self.config._fetch_from_bank(date(2026, 1, 16), date(2026, 2, 16))
        first = self._body(post.call_args_list[1])
        self.assertEqual((first['apiMethod'], first['apiReqType']),
                         ('DOCUMENT', 'AccountStatement'))
        params = first['reqParams']
        self.assertEqual(params['dateFrom'], '16.01.2026')
        self.assertEqual(params['dateTill'], '16.02.2026')
        self.assertEqual(params['pageId'], 0)
        self.assertEqual(params['limitRowCount'], 100)
        self.assertEqual(params['accounts'][0]['iban'], OWN_IBAN)
        self.assertEqual(params['accounts'][0]['currencyId'], [980])
        self.assertEqual(self._body(post.call_args_list[2])['reqParams']['pageId'], 1)
        self.assertEqual([d['id'] for d in raw['documents']], [1, 2])
        self.assertEqual(post.call_count, 3)

    def test_parse_transactions(self):
        raw = {'iban': OWN_IBAN, 'currency_id': 980, 'documents': [
            _doc(1, 571776, 0), _doc(2, 10050, 1), _doc(3, 500, 1, currencyId=840),
            _doc(4, 0, 1)]}
        out, inc = self.config._parse_transactions(raw)
        self.assertEqual(out['id'], 'EXIM-1')
        self.assertAlmostEqual(out['amount'], -5717.76)
        self.assertEqual(out['date'], '2026-01-17')
        self.assertEqual(out['partner_name'], 'ТОВ Отримувач')
        self.assertEqual(out['partner_iban'], OTHER_IBAN)
        self.assertEqual(out['partner_edrpou'], '22222222')
        self.assertAlmostEqual(inc['amount'], 100.5)
        self.assertEqual(inc['partner_name'], 'ТОВ Платник')
        self.assertEqual(inc['partner_edrpou'], '11111111')
        self.assertEqual(inc['description'], 'Оплата 2')

    def test_direction_by_iban_without_operation_type(self):
        doc = _doc(5, 1000, 0)
        doc.pop('operationTypeId')
        (tx,) = self.config._parse_transactions({'iban': OWN_IBAN, 'documents': [doc]})
        self.assertAlmostEqual(tx['amount'], -10.0)

    def test_sync_creates_statement_without_duplicates(self):
        responses = [_auth(), _page([_doc(1, 571776, 0), _doc(2, 10050, 1)])]
        with self._patch(*responses):
            self.config._create_and_run_job(date(2026, 1, 16), date(2026, 1, 17))
        lines = self.env['account.bank.statement.line'].search(
            [('journal_id', '=', self.journal.id)])
        self.assertEqual(len(lines), 2)
        self.assertAlmostEqual(sum(lines.mapped('amount')), -5717.76 + 100.5)
        with self._patch(_page([_doc(1, 571776, 0), _doc(2, 10050, 1)])):
            self.config._create_and_run_job(date(2026, 1, 16), date(2026, 1, 17))
        self.assertEqual(self.env['account.bank.statement.line'].search_count(
            [('journal_id', '=', self.journal.id)]), 2)

    def test_test_connection(self):
        with self._patch(_auth(), _process({
                'clientCode': '2343269764', 'clientName': 'CONTRAGENTXXX',
                'apiPackName': 'Інформаційний', 'accessDateStart': '01.12.2026',
                'accessDateFinish': '31.12.2027', 'accessStatus': 'Open'})):
            action = self.config.action_test_connection()
        self.assertIn('CONTRAGENTXXX', action['params']['message'])
        self.assertIn('Open', action['params']['message'])
