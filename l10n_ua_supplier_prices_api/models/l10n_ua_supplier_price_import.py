import base64
import json
import logging
from urllib.parse import urljoin, urlparse

import requests

from odoo import models, _
from odoo.exceptions import UserError

from odoo.addons.l10n_ua_supplier_prices_base.tools.json_path import resolve_first

from . import safe_url

_logger = logging.getLogger(__name__)

MAX_REDIRECTS = 5
REDIRECT_CODES = (301, 302, 303, 307, 308)


class L10nUaSupplierPriceImport(models.Model):
    _inherit = 'l10n_ua.supplier.price.import'

    def _do_fetch(self):
        self.ensure_one()
        if self.source_id.fetcher_type == 'api':
            return self._fetch_api()
        return super()._do_fetch()

    def _fetch_api(self):
        self.ensure_one()
        config = self._get_connection_config()
        url = config.get('url')
        if not url:
            raise UserError(_("API config must include 'url'."))

        timeout = self.source_id.fetch_timeout
        session = requests.Session()
        self._apply_auth(session, config)
        headers = dict(config.get('headers') or {})
        params = config.get('params') or {}
        method = (config.get('method') or 'GET').upper()
        body = config.get('body')
        # Ключі (auth, заголовки з конфігу) — лише на сервер з конфігу (#774).
        trusted = safe_url.origin(url)

        try:
            response, url = self._api_request(
                session, trusted, method, url, timeout,
                params=params, headers=headers, body=body,
            )
            response.raise_for_status()
        except requests.exceptions.Timeout as e:
            raise UserError(_("API timeout after %(t)ss: %(e)s", t=timeout, e=e))
        except requests.exceptions.RequestException as e:
            raise UserError(_("API request failed: %s") % e)

        response_type = config.get('response_type', 'file')

        if response_type == 'json_indirect':
            try:
                data = response.json()
            except ValueError as e:
                raise UserError(_("Expected JSON response, got: %s") % e)
            file_url = resolve_first(data, config.get('json_indirect_path', ''))
            if not file_url or not isinstance(file_url, str):
                raise UserError(_(
                    "Path '%s' did not resolve to a file URL in JSON response.",
                    config.get('json_indirect_path'),
                ))
            try:
                file_resp, file_url = self._api_request(
                    session, trusted, 'GET', file_url, timeout,
                )
                file_resp.raise_for_status()
            except requests.exceptions.RequestException as e:
                raise UserError(_("Indirect file fetch failed: %s") % e)
            content = file_resp.content
            filename = self._extract_filename(file_resp, file_url)
        else:
            content = response.content
            filename = self._extract_filename(response, url)

        self.write({
            'raw_file': base64.b64encode(content).decode(),
            'raw_filename': filename,
        })

    def _api_request(self, session, trusted, method, url, timeout,
                     params=None, headers=None, body=None):
        """Запит із перевіркою адреси на кожному кроці переспрямування.

        - кожна адреса (і з конфігу, і з відповіді, і з Location) — через
          safe_url.check_url: лише https, без внутрішніх мереж і метаданих;
        - сесія з авторизацією, заголовки, параметри й тіло з конфігу йдуть
          лише на `trusted` (схема/хост/порт адреси з конфігу); на чужий
          хост — чистий запит без ключів.
        Повертає (response, кінцева адреса).
        """
        for _step in range(MAX_REDIRECTS + 1):
            safe_url.check_url(url)
            same = safe_url.origin(url) == trusted
            kwargs = {'timeout': (timeout, timeout), 'allow_redirects': False}
            if same:
                if params:
                    kwargs['params'] = params
                if headers:
                    kwargs['headers'] = headers
                if body:
                    kwargs['json'] = body
                response = session.request(method, url, **kwargs)
            else:
                response = requests.Session().request(method, url, **kwargs)
            location = (response.headers or {}).get('Location')
            if response.status_code not in REDIRECT_CODES or not location:
                return response, url
            if response.status_code not in (307, 308):
                method, body = 'GET', None
            # Параметри вже в адресі переспрямування.
            params = None
            url = urljoin(url, location)
        raise UserError(_("Too many redirects (more than %s).", MAX_REDIRECTS))

    def _get_connection_config(self):
        """Розпарсити connection_config JSON. {} якщо порожнє."""
        raw = self.source_id.sudo().connection_config
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            raise UserError(_(
                "Invalid connection_config JSON on source '%s'",
            ) % self.source_id.name)

    def _apply_auth(self, session, config):
        auth_type = (config.get('auth_type') or 'none').lower()
        if auth_type == 'none':
            return
        if auth_type == 'basic':
            session.auth = (config.get('username', ''), config.get('password', ''))
            return
        if auth_type == 'bearer':
            token = config.get('token', '')
            session.headers['Authorization'] = f'Bearer {token}'
            return
        if auth_type == 'api_key_header':
            name = config.get('header_name') or 'X-API-Key'
            session.headers[name] = config.get('token', '')
            return
        raise UserError(_("Unknown auth_type: %s") % auth_type)

    def _extract_filename(self, response, url):
        """Витягти ім'я файлу з Content-Disposition, інакше з URL."""
        disposition = response.headers.get('Content-Disposition', '')
        if 'filename=' in disposition:
            part = disposition.split('filename=')[1].strip()
            return part.strip('"').strip("'").split(';')[0].strip()
        parsed = urlparse(url)
        name = parsed.path.rsplit('/', 1)[-1]
        return name or 'downloaded_file'
