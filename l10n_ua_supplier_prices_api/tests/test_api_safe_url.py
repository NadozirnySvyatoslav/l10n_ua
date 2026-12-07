"""#774: адреси API постачальника — https, без внутрішніх мереж і метаданих,
ключі не йдуть на адресу з відповіді постачальника."""

import json
from unittest.mock import patch

import requests

from odoo.tests import TransactionCase, tagged

from .test_api_fetcher import _make_response

RESOLVE = 'odoo.addons.l10n_ua_supplier_prices_api.models.safe_url._resolve'
PUBLIC_IP = '93.184.216.34'


def _resolver(mapping):
    def resolve(host, port):
        return {mapping.get(host, PUBLIC_IP)}
    return resolve


@tagged('post_install', '-at_install')
class TestApiSafeUrl(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({
            'name': 'API Supplier 774', 'supplier_rank': 1,
        })
        cls.mapping = cls.env['l10n_ua.supplier.price.mapping'].create({
            'name': 'API 774 Mapping',
            'record_path': 'items',
            'field_ids': [
                (0, 0, {'target': 'sku', 'source_path': 'code', 'required': True}),
                (0, 0, {'target': 'price', 'source_path': 'price',
                        'required': True, 'transform': 'to_float'}),
            ],
        })

    def _fetch(self, config):
        source = self.env['l10n_ua.supplier.price.source'].create({
            'name': 'API 774',
            'partner_id': self.partner.id,
            'fetcher_type': 'api',
            'parser_type': 'json',
            'mapping_id': self.mapping.id,
            'connection_config': json.dumps(config),
        })
        imp = self.env['l10n_ua.supplier.price.import'].create({'source_id': source.id})
        imp.action_fetch()
        return imp

    # --- адреса з конфігу ---

    @patch('requests.Session.request')
    def test_http_rejected(self, mock_request):
        with patch(RESOLVE, side_effect=_resolver({})):
            imp = self._fetch({'url': 'http://example.com/p'})
        self.assertEqual(imp.state, 'error')
        self.assertIn('https', imp.error_log)
        mock_request.assert_not_called()

    @patch('requests.Session.request')
    def test_internal_addresses_rejected(self, mock_request):
        for ip in ('127.0.0.1', '10.1.2.3', '192.168.0.10', '172.16.5.5',
                   '169.254.169.254', '::1', 'fd00:ec2::254', '::ffff:127.0.0.1',
                   '0.0.0.0', '100.64.0.1'):
            with self.subTest(ip=ip), patch(RESOLVE, return_value={ip}):
                imp = self._fetch({'url': 'https://supplier.example/p'})
                self.assertEqual(imp.state, 'error')
                self.assertIn('non-public', imp.error_log)
        mock_request.assert_not_called()

    @patch('requests.Session.request')
    def test_any_private_resolution_rejected(self, mock_request):
        """Хост з кількома A-записами: досить одного внутрішнього."""
        with patch(RESOLVE, return_value={PUBLIC_IP, '10.0.0.5'}):
            imp = self._fetch({'url': 'https://supplier.example/p'})
        self.assertEqual(imp.state, 'error')
        mock_request.assert_not_called()

    @patch('requests.Session.request')
    def test_credentials_in_url_rejected(self, mock_request):
        with patch(RESOLVE, side_effect=_resolver({})):
            imp = self._fetch({'url': 'https://u:p@example.com/p'})
        self.assertEqual(imp.state, 'error')
        mock_request.assert_not_called()

    # --- json_indirect: адреса з відповіді постачальника ---

    @patch('requests.Session.request', autospec=True)
    def test_indirect_foreign_host_gets_no_keys(self, mock_request):
        mock_request.side_effect = [
            _make_response(json_data={'url': 'https://cdn.other.example/p.json'}),
            _make_response(content=b'{"items": []}'),
        ]
        with patch(RESOLVE, side_effect=_resolver({})):
            imp = self._fetch({
                'url': 'https://api.example.com/price',
                'auth_type': 'bearer', 'token': 'S3CRET',
                'headers': {'X-Extra': 'H1'},
                'params': {'key': 'P1'},
                'response_type': 'json_indirect', 'json_indirect_path': 'url',
            })
        self.assertEqual(imp.state, 'fetched', imp.error_log)
        first, second = mock_request.call_args_list
        first_session = first.args[0]
        self.assertEqual(first_session.headers.get('Authorization'), 'Bearer S3CRET')
        self.assertEqual(first.kwargs['headers'], {'X-Extra': 'H1'})
        second_session = second.args[0]
        self.assertEqual(second.args[2], 'https://cdn.other.example/p.json')
        self.assertNotIn('Authorization', second_session.headers)
        self.assertIsNone(second_session.auth)
        self.assertNotIn('headers', second.kwargs)
        self.assertNotIn('params', second.kwargs)

    @patch('requests.Session.request', autospec=True)
    def test_indirect_same_host_keeps_keys(self, mock_request):
        mock_request.side_effect = [
            _make_response(json_data={'url': 'https://api.example.com/files/p.json'}),
            _make_response(content=b'{"items": []}'),
        ]
        with patch(RESOLVE, side_effect=_resolver({})):
            imp = self._fetch({
                'url': 'https://api.example.com/price',
                'auth_type': 'api_key_header', 'header_name': 'X-Key', 'token': 'K',
                'response_type': 'json_indirect', 'json_indirect_path': 'url',
            })
        self.assertEqual(imp.state, 'fetched', imp.error_log)
        second_session = mock_request.call_args_list[1].args[0]
        self.assertEqual(second_session.headers.get('X-Key'), 'K')

    @patch('requests.Session.request')
    def test_indirect_to_metadata_rejected(self, mock_request):
        mock_request.return_value = _make_response(
            json_data={'url': 'https://meta.internal/latest/meta-data/'},
        )
        with patch(RESOLVE, side_effect=_resolver({'meta.internal': '169.254.169.254'})):
            imp = self._fetch({
                'url': 'https://api.example.com/price', 'token': 'S',
                'auth_type': 'bearer',
                'response_type': 'json_indirect', 'json_indirect_path': 'url',
            })
        self.assertEqual(imp.state, 'error')
        self.assertIn('non-public', imp.error_log)
        mock_request.assert_called_once()

    @patch('requests.Session.request')
    def test_indirect_http_rejected(self, mock_request):
        mock_request.return_value = _make_response(json_data={'url': 'http://api.example.com/f'})
        with patch(RESOLVE, side_effect=_resolver({})):
            imp = self._fetch({
                'url': 'https://api.example.com/price',
                'response_type': 'json_indirect', 'json_indirect_path': 'url',
            })
        self.assertEqual(imp.state, 'error')
        mock_request.assert_called_once()

    # --- переспрямування ---

    @patch('requests.Session.request')
    def test_redirect_to_internal_rejected(self, mock_request):
        mock_request.return_value = _make_response(
            status=302, headers={'Location': 'https://intranet.local/admin'},
        )
        with patch(RESOLVE, side_effect=_resolver({'intranet.local': '10.0.0.1'})):
            imp = self._fetch({'url': 'https://api.example.com/price'})
        self.assertEqual(imp.state, 'error')
        self.assertIn('non-public', imp.error_log)
        mock_request.assert_called_once()
        self.assertFalse(mock_request.call_args.kwargs['allow_redirects'])

    @patch('requests.Session.request', autospec=True)
    def test_redirect_foreign_host_followed_without_keys(self, mock_request):
        mock_request.side_effect = [
            _make_response(status=302, headers={'Location': 'https://s3.example.net/f.json'}),
            _make_response(content=b'{"items": []}'),
        ]
        with patch(RESOLVE, side_effect=_resolver({})):
            imp = self._fetch({
                'url': 'https://api.example.com/price', 'method': 'POST',
                'body': {'a': 1}, 'auth_type': 'basic',
                'username': 'u', 'password': 'p',
            })
        self.assertEqual(imp.state, 'fetched', imp.error_log)
        second = mock_request.call_args_list[1]
        self.assertEqual(second.args[1:], ('GET', 'https://s3.example.net/f.json'))
        self.assertIsNone(second.args[0].auth)
        self.assertNotIn('json', second.kwargs)
        self.assertEqual(imp.raw_filename, 'f.json')

    @patch('requests.Session.request')
    def test_redirect_loop_stops(self, mock_request):
        mock_request.return_value = _make_response(
            status=302, headers={'Location': '/again'},
        )
        with patch(RESOLVE, side_effect=_resolver({})):
            imp = self._fetch({'url': 'https://api.example.com/price'})
        self.assertEqual(imp.state, 'error')
        self.assertIn('redirect', imp.error_log.lower())
        self.assertEqual(mock_request.call_count, 6)

    def test_status_raise_after_redirects(self):
        """raise_for_status після переспрямувань — як і раніше, помилка імпорту."""
        with patch('requests.Session.request') as mock_request, \
                patch(RESOLVE, side_effect=_resolver({})):
            mock_request.side_effect = requests.exceptions.ConnectionError('down')
            imp = self._fetch({'url': 'https://api.example.com/price'})
        self.assertEqual(imp.state, 'error')
        self.assertIn('failed', imp.error_log.lower())
