import base64
import io
import json
import logging
import os

import paramiko

from odoo import api, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


# #774: невідомий ключ хоста — завжди відмова. Новий сервер додається через
# "host_key" у конфігу (рядок з known_hosts без імені хоста).
HOST_KEY_POLICIES = {
    'reject': paramiko.RejectPolicy,
}
INSECURE_HOST_KEY_POLICIES = ('auto_add', 'warning')

# Каталог, з якого дозволено key_file (ir.config_parameter, задає адміністратор).
KEY_DIR_PARAM = 'l10n_ua_supplier_prices_sftp.key_dir'

PRIVATE_KEY_CLASSES = ('Ed25519Key', 'ECDSAKey', 'RSAKey')


class L10nUaSupplierPriceImport(models.Model):
    _inherit = 'l10n_ua.supplier.price.import'

    def _do_fetch(self):
        self.ensure_one()
        if self.source_id.fetcher_type == 'sftp':
            return self._fetch_sftp()
        return super()._do_fetch()

    def _fetch_sftp(self):
        self.ensure_one()
        config = self._get_connection_config_sftp()

        host = config['host']
        port = int(config.get('port', 22))
        username = config['username']
        remote_path = config['remote_path']
        password = config.get('password')
        private_key = config.get('private_key')
        key_file = config.get('key_file')
        key_passphrase = config.get('key_passphrase')
        policy_name = config.get('host_key_policy', 'reject')
        timeout = self.source_id.fetch_timeout

        if policy_name in INSECURE_HOST_KEY_POLICIES:
            raise UserError(_(
                "host_key_policy '%s' is not allowed: it accepts any server key. "
                "Add the server key as \"host_key\" (e.g. \"ssh-ed25519 AAAA...\") "
                "to the connection config.",
                policy_name,
            ))
        policy_cls = HOST_KEY_POLICIES.get(policy_name)
        if not policy_cls:
            raise UserError(_(
                "Unknown host_key_policy '%(p)s'. Allowed: %(a)s",
                p=policy_name, a=', '.join(HOST_KEY_POLICIES),
            ))

        client = paramiko.SSHClient()
        client.load_system_host_keys()
        if config.get('host_key'):
            self._sftp_add_host_key(client, host, port, config['host_key'])
        client.set_missing_host_key_policy(policy_cls())

        try:
            connect_kwargs = {
                'hostname': host,
                'port': port,
                'username': username,
                'timeout': timeout,
                'banner_timeout': timeout,
                'auth_timeout': timeout,
                # #774: лише ключ/пароль з конфігу — не ключі з ~/.ssh
                # і не ssh-agent користувача, від якого працює Odoo.
                'allow_agent': False,
                'look_for_keys': False,
            }
            if private_key:
                connect_kwargs['pkey'] = self._sftp_load_private_key(
                    private_key, key_passphrase)
            elif key_file:
                connect_kwargs['key_filename'] = self._sftp_check_key_file(key_file)
                if key_passphrase:
                    connect_kwargs['passphrase'] = key_passphrase
            elif password:
                connect_kwargs['password'] = password
            else:
                raise UserError(_(
                    "SFTP config must include 'password', 'private_key' or 'key_file'."))

            try:
                client.connect(**connect_kwargs)
            except paramiko.AuthenticationException as e:
                raise UserError(_("SFTP authentication failed: %s") % e)
            except (paramiko.SSHException, OSError) as e:
                raise UserError(_("SFTP connection failed: %s") % e)

            try:
                sftp = client.open_sftp()
            except paramiko.SSHException as e:
                raise UserError(_("Cannot open SFTP channel: %s") % e)

            try:
                with sftp.open(remote_path, 'rb') as remote_file:
                    content = remote_file.read()
            except IOError as e:
                raise UserError(_(
                    "Cannot read remote file '%(p)s': %(e)s",
                    p=remote_path, e=e,
                ))
            finally:
                sftp.close()
        finally:
            client.close()

        filename = os.path.basename(remote_path) or 'sftp_download'
        self.write({
            'raw_file': base64.b64encode(content).decode(),
            'raw_filename': filename,
        })

    @api.model
    def _sftp_add_host_key(self, client, host, port, host_key):
        """Додати відомий ключ сервера: "ssh-ed25519 AAAA..." (як у known_hosts)."""
        name = host if port == 22 else '[%s]:%s' % (host, port)
        entry = None
        try:
            entry = paramiko.hostkeys.HostKeyEntry.from_line(
                '%s %s' % (name, str(host_key).strip()))
        except (paramiko.SSHException, paramiko.hostkeys.InvalidHostKey,
                ValueError, TypeError):
            entry = None
        if not entry or not entry.key:
            raise UserError(_(
                "Invalid host_key: expected \"<type> <base64>\", "
                "e.g. \"ssh-ed25519 AAAA...\"."))
        client.get_host_keys().add(name, entry.key.get_name(), entry.key)

    @api.model
    def _sftp_load_private_key(self, private_key, passphrase=None):
        """Приватний ключ з тексту (PEM/OpenSSH) у конфігу."""
        for cls_name in PRIVATE_KEY_CLASSES:
            key_cls = getattr(paramiko, cls_name, None)
            if not key_cls:
                continue
            try:
                return key_cls.from_private_key(
                    io.StringIO(private_key), password=passphrase or None)
            except paramiko.PasswordRequiredException:
                raise UserError(_("private_key is encrypted: set key_passphrase."))
            except (paramiko.SSHException, ValueError, TypeError):
                continue
        raise UserError(_("Cannot load private_key (supported: Ed25519, ECDSA, RSA)."))

    @api.model
    def _sftp_check_key_file(self, key_file):
        """key_file — лише всередині каталогу з параметра KEY_DIR_PARAM."""
        key_dir = self.env['ir.config_parameter'].sudo().get_param(KEY_DIR_PARAM)
        if not key_dir:
            raise UserError(_(
                "key_file is disabled: put the key into \"private_key\", or ask "
                "the administrator to set system parameter %s to the key directory.",
                KEY_DIR_PARAM,
            ))
        base = os.path.realpath(key_dir)
        path = os.path.realpath(os.path.join(base, str(key_file)))
        if os.path.commonpath([base, path]) != base or path == base:
            raise UserError(_(
                "key_file must be inside %(d)s (system parameter %(p)s).",
                d=key_dir, p=KEY_DIR_PARAM,
            ))
        return path

    def _get_connection_config_sftp(self):
        """Strict validation для SFTP-specific config."""
        raw = self.source_id.sudo().connection_config
        if not raw:
            raise UserError(_("SFTP source requires connection_config."))
        try:
            config = json.loads(raw)
        except (ValueError, TypeError):
            raise UserError(_(
                "Invalid connection_config JSON on source '%s'",
            ) % self.source_id.name)
        for required in ('host', 'username', 'remote_path'):
            if not config.get(required):
                raise UserError(_(
                    "SFTP config missing required field '%s'",
                ) % required)
        return config
