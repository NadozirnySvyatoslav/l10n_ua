"""Перевірка адрес для HTTP-запитів до постачальників (#774).

- лише https;
- хост не резолвиться в приватні, loopback, link-local (метадані хмари
  169.254.169.254, fd00:ec2::254), multicast, зарезервовані адреси;
- без логіна/пароля в самій адресі.

Обмеження: між перевіркою і з'єднанням DNS може змінитись (rebinding) —
захист від типових помилок і SSRF через конфіг/відповідь постачальника,
а не від атакувальника з контролем DNS.
"""

import ipaddress
import socket
from urllib.parse import urlsplit

from odoo import _
from odoo.exceptions import UserError


def _resolve(host, port):
    """Усі IP, у які резолвиться хост. Окрема функція — щоб мокати в тестах."""
    infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    return {info[4][0] for info in infos}


def _is_public_ip(ip_str):
    ip = ipaddress.ip_address(ip_str.split('%', 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def origin(url):
    """(схема, хост, порт) — для порівняння «той самий сервер»."""
    parts = urlsplit(url)
    scheme = (parts.scheme or '').lower()
    port = parts.port or (443 if scheme == 'https' else 80)
    return scheme, (parts.hostname or '').lower(), port


def check_url(url):
    """UserError, якщо на адресу не можна робити запит. Повертає url."""
    if not isinstance(url, str) or not url.strip():
        raise UserError(_("Empty URL."))
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        raise UserError(_("Invalid URL: %s", url))
    if (parts.scheme or '').lower() != 'https':
        raise UserError(_("Only https:// URLs are allowed: %s", url))
    if parts.username or parts.password:
        raise UserError(_("Credentials in URL are not allowed; use auth_type in config."))
    host = parts.hostname
    if not host:
        raise UserError(_("URL has no host: %s", url))
    try:
        addresses = _resolve(host, port or 443)
    except (socket.gaierror, UnicodeError, OSError) as e:
        raise UserError(_("Cannot resolve host '%(h)s': %(e)s", h=host, e=e))
    if not addresses:
        raise UserError(_("Cannot resolve host '%s'.", host))
    for address in addresses:
        if not _is_public_ip(address):
            raise UserError(_(
                "Host '%(h)s' resolves to a non-public address (%(a)s); "
                "requests to internal networks and cloud metadata are not allowed.",
                h=host, a=address,
            ))
    return url
