"""Тести SFTP fetcher. paramiko мокований."""

import base64
import io
import json
import os
import tempfile
from unittest.mock import patch, MagicMock

import paramiko

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSftpFetcher(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({
            'name': 'SFTP Supplier', 'supplier_rank': 1,
        })
        cls.uah = cls.env.ref('base.UAH')
        cls.mapping = cls.env['l10n_ua.supplier.price.mapping'].create({
            'name': 'SFTP Test',
            'record_path': 'items',
            'field_ids': [
                (0, 0, {'target': 'sku', 'source_path': 'code', 'required': True}),
                (0, 0, {'target': 'price', 'source_path': 'price', 'required': True,
                        'transform': 'to_float'}),
            ],
        })

    def _make_source(self, connection_config):
        return self.env['l10n_ua.supplier.price.source'].create({
            'name': 'SFTP Source',
            'partner_id': self.partner.id,
            'fetcher_type': 'sftp',
            'parser_type': 'json',
            'mapping_id': self.mapping.id,
            'currency_default_id': self.uah.id,
            'connection_config': json.dumps(connection_config),
        })

    def _make_import(self, source):
        return self.env['l10n_ua.supplier.price.import'].create({'source_id': source.id})

    def _make_mock_sshclient(self, file_content=b''):
        """Створити mock SSHClient з sftp.open() що повертає buffer."""
        mock_client = MagicMock()
        mock_sftp = MagicMock()
        # sftp.open() returns context manager-like object
        mock_file = MagicMock()
        mock_file.read.return_value = file_content
        mock_file.__enter__ = MagicMock(return_value=mock_file)
        mock_file.__exit__ = MagicMock(return_value=False)
        mock_sftp.open.return_value = mock_file
        mock_client.open_sftp.return_value = mock_sftp
        return mock_client, mock_sftp

    @patch('paramiko.SSHClient')
    def test_fetch_with_password(self, MockSSHClient):
        mock_client, mock_sftp = self._make_mock_sshclient(b'{"items":[{"code":"X","price":"10"}]}')
        MockSSHClient.return_value = mock_client
        source = self._make_source({
            'host': 'sftp.example.com',
            'username': 'user',
            'password': 'pass',
            'remote_path': '/exports/prices.json',
        })
        imp = self._make_import(source)
        imp.action_fetch()
        self.assertEqual(imp.state, 'fetched')
        self.assertEqual(imp.raw_filename, 'prices.json')
        # connect called with password
        mock_client.connect.assert_called_once()
        kwargs = mock_client.connect.call_args.kwargs
        self.assertEqual(kwargs['password'], 'pass')
        self.assertEqual(kwargs['hostname'], 'sftp.example.com')
        self.assertEqual(kwargs['port'], 22)
        # cleanup called
        mock_client.close.assert_called_once()

    @patch('paramiko.SSHClient')
    def test_fetch_with_key_file(self, MockSSHClient):
        """#774: key_file — лише всередині каталогу з системного параметра."""
        mock_client, _sftp = self._make_mock_sshclient(b'data')
        MockSSHClient.return_value = mock_client
        with tempfile.TemporaryDirectory() as key_dir:
            self.env['ir.config_parameter'].sudo().set_param(
                'l10n_ua_supplier_prices_sftp.key_dir', key_dir)
            source = self._make_source({
                'host': 'h', 'username': 'u',
                'key_file': 'supplier.pem',
                'remote_path': '/p.csv',
            })
            imp = self._make_import(source)
            imp.action_fetch()
            self.assertEqual(imp.state, 'fetched', imp.error_log)
            kwargs = mock_client.connect.call_args.kwargs
            self.assertEqual(kwargs['key_filename'],
                             os.path.join(os.path.realpath(key_dir), 'supplier.pem'))
            self.assertNotIn('password', kwargs)
            self.assertFalse(kwargs['allow_agent'])
            self.assertFalse(kwargs['look_for_keys'])

    @patch('paramiko.SSHClient')
    def test_key_file_outside_key_dir_rejected(self, MockSSHClient):
        mock_client, _sftp = self._make_mock_sshclient(b'data')
        MockSSHClient.return_value = mock_client
        with tempfile.TemporaryDirectory() as key_dir:
            self.env['ir.config_parameter'].sudo().set_param(
                'l10n_ua_supplier_prices_sftp.key_dir', key_dir)
            for path in ('/etc/ssh/ssh_host_rsa_key', '../../root/.ssh/id_rsa', '.'):
                with self.subTest(path=path):
                    source = self._make_source({
                        'host': 'h', 'username': 'u', 'key_file': path,
                        'remote_path': '/p.csv',
                    })
                    imp = self._make_import(source)
                    imp.action_fetch()
                    self.assertEqual(imp.state, 'error')
                    self.assertIn('key_file', imp.error_log)
        mock_client.connect.assert_not_called()

    @patch('paramiko.SSHClient')
    def test_key_file_disabled_without_key_dir(self, MockSSHClient):
        mock_client, _sftp = self._make_mock_sshclient(b'data')
        MockSSHClient.return_value = mock_client
        self.env['ir.config_parameter'].sudo().set_param(
            'l10n_ua_supplier_prices_sftp.key_dir', False)
        source = self._make_source({
            'host': 'h', 'username': 'u', 'key_file': '/tmp/key.pem',
            'remote_path': '/p.csv',
        })
        imp = self._make_import(source)
        imp.action_fetch()
        self.assertEqual(imp.state, 'error')
        self.assertIn('private_key', imp.error_log)
        mock_client.connect.assert_not_called()

    @patch('paramiko.SSHClient')
    def test_fetch_with_private_key_text(self, MockSSHClient):
        mock_client, _sftp = self._make_mock_sshclient(b'data')
        MockSSHClient.return_value = mock_client
        key = paramiko.RSAKey.generate(1024)
        buf = io.StringIO()
        key.write_private_key(buf)
        source = self._make_source({
            'host': 'h', 'username': 'u', 'private_key': buf.getvalue(),
            'remote_path': '/p.csv',
        })
        imp = self._make_import(source)
        imp.action_fetch()
        self.assertEqual(imp.state, 'fetched', imp.error_log)
        kwargs = mock_client.connect.call_args.kwargs
        self.assertEqual(kwargs['pkey'].get_base64(), key.get_base64())
        self.assertNotIn('key_filename', kwargs)
        self.assertFalse(kwargs['allow_agent'])
        self.assertFalse(kwargs['look_for_keys'])

    def test_bad_private_key_text(self):
        source = self._make_source({
            'host': 'h', 'username': 'u', 'private_key': 'not a key',
            'remote_path': '/p.csv',
        })
        imp = self._make_import(source)
        imp.action_fetch()
        self.assertEqual(imp.state, 'error')
        self.assertIn('private_key', imp.error_log)

    @patch('paramiko.SSHClient')
    def test_insecure_host_key_policies_rejected(self, MockSSHClient):
        mock_client, _sftp = self._make_mock_sshclient(b'data')
        MockSSHClient.return_value = mock_client
        for policy in ('auto_add', 'warning'):
            with self.subTest(policy=policy):
                source = self._make_source({
                    'host': 'h', 'username': 'u', 'password': 'p',
                    'remote_path': '/p', 'host_key_policy': policy,
                })
                imp = self._make_import(source)
                imp.action_fetch()
                self.assertEqual(imp.state, 'error')
                self.assertIn('host_key', imp.error_log)
        mock_client.connect.assert_not_called()

    @patch('paramiko.SSHClient')
    def test_reject_policy_and_host_key(self, MockSSHClient):
        mock_client, _sftp = self._make_mock_sshclient(b'data')
        MockSSHClient.return_value = mock_client
        host_keys = paramiko.HostKeys()
        mock_client.get_host_keys.return_value = host_keys
        server_key = paramiko.RSAKey.generate(1024)
        source = self._make_source({
            'host': 'sftp.example.com', 'port': 2222, 'username': 'u', 'password': 'p',
            'remote_path': '/p',
            'host_key': 'ssh-rsa %s' % server_key.get_base64(),
        })
        imp = self._make_import(source)
        imp.action_fetch()
        self.assertEqual(imp.state, 'fetched', imp.error_log)
        policy = mock_client.set_missing_host_key_policy.call_args.args[0]
        self.assertIsInstance(policy, paramiko.RejectPolicy)
        known = host_keys.lookup('[sftp.example.com]:2222')
        self.assertEqual(known['ssh-rsa'].get_base64(), server_key.get_base64())

    def test_bad_host_key(self):
        source = self._make_source({
            'host': 'h', 'username': 'u', 'password': 'p', 'remote_path': '/p',
            'host_key': 'garbage',
        })
        imp = self._make_import(source)
        imp.action_fetch()
        self.assertEqual(imp.state, 'error')
        self.assertIn('host_key', imp.error_log)

    @patch('paramiko.SSHClient')
    def test_fetch_custom_port(self, MockSSHClient):
        mock_client, _sftp = self._make_mock_sshclient(b'data')
        MockSSHClient.return_value = mock_client
        source = self._make_source({
            'host': 'h', 'port': 2222, 'username': 'u', 'password': 'p',
            'remote_path': '/p',
        })
        imp = self._make_import(source)
        imp.action_fetch()
        kwargs = mock_client.connect.call_args.kwargs
        self.assertEqual(kwargs['port'], 2222)

    @patch('paramiko.SSHClient')
    def test_fetch_authentication_error(self, MockSSHClient):
        mock_client = MagicMock()
        mock_client.connect.side_effect = paramiko.AuthenticationException("bad creds")
        MockSSHClient.return_value = mock_client
        source = self._make_source({
            'host': 'h', 'username': 'u', 'password': 'wrong', 'remote_path': '/p',
        })
        imp = self._make_import(source)
        imp.action_fetch()
        self.assertEqual(imp.state, 'error')
        self.assertIn('authentication failed', imp.error_log.lower())

    @patch('paramiko.SSHClient')
    def test_fetch_connection_error(self, MockSSHClient):
        mock_client = MagicMock()
        mock_client.connect.side_effect = OSError("connection refused")
        MockSSHClient.return_value = mock_client
        source = self._make_source({
            'host': 'h', 'username': 'u', 'password': 'p', 'remote_path': '/p',
        })
        imp = self._make_import(source)
        imp.action_fetch()
        self.assertEqual(imp.state, 'error')
        self.assertIn('connection failed', imp.error_log.lower())

    @patch('paramiko.SSHClient')
    def test_fetch_remote_file_not_found(self, MockSSHClient):
        mock_client = MagicMock()
        mock_sftp = MagicMock()
        mock_sftp.open.side_effect = IOError("No such file")
        mock_client.open_sftp.return_value = mock_sftp
        MockSSHClient.return_value = mock_client
        source = self._make_source({
            'host': 'h', 'username': 'u', 'password': 'p',
            'remote_path': '/missing.csv',
        })
        imp = self._make_import(source)
        imp.action_fetch()
        self.assertEqual(imp.state, 'error')
        self.assertIn('Cannot read remote file', imp.error_log)

    def test_missing_required_config_field(self):
        source = self._make_source({'host': 'h'})  # no username, no remote_path
        imp = self._make_import(source)
        imp.action_fetch()
        self.assertEqual(imp.state, 'error')
        self.assertIn('username', imp.error_log)

    def test_no_auth_method(self):
        source = self._make_source({
            'host': 'h', 'username': 'u', 'remote_path': '/p',
            # no password, no key_file
        })
        imp = self._make_import(source)
        imp.action_fetch()
        self.assertEqual(imp.state, 'error')
        self.assertIn('password', imp.error_log)

    def test_unknown_host_key_policy(self):
        source = self._make_source({
            'host': 'h', 'username': 'u', 'password': 'p', 'remote_path': '/p',
            'host_key_policy': 'crazy_policy',
        })
        imp = self._make_import(source)
        imp.action_fetch()
        self.assertEqual(imp.state, 'error')
        self.assertIn('host_key_policy', imp.error_log)

    @patch('paramiko.SSHClient')
    def test_full_pipeline_sftp_then_parse(self, MockSSHClient):
        """Fetch JSON через SFTP, потім parse через JSON parser base."""
        payload = b'{"items":[{"code":"A","price":"10"},{"code":"B","price":"20"}]}'
        mock_client, _sftp = self._make_mock_sshclient(payload)
        MockSSHClient.return_value = mock_client
        source = self._make_source({
            'host': 'h', 'username': 'u', 'password': 'p',
            'remote_path': '/prices.json',
        })
        imp = self._make_import(source)
        imp.action_fetch()
        self.assertEqual(imp.state, 'fetched')
        imp.action_parse()
        self.assertEqual(imp.state, 'parsed')
        self.assertEqual(len(imp.line_ids), 2)
