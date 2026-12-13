#!/usr/bin/env python3
"""Нові зовнішні хости в доданих рядках diff (stdin). Друкує хости поза білим списком через пробіл.

Хост береться з повного authority через urllib.parse: userinfo (усе до останнього '@') і порт
відкидаються, порівнюється лише hostname — точний збіг, без підрядків.
  https://www.odoo.com@evil.example/  -> evil.example (не www.odoo.com)
  https://evil-odoo.com/              -> evil-odoo.com
Адреса, яку не вдалося розібрати, вважається новою (друкується як є).

Запуск: git diff BASE HEAD -- '*.py' ... | python3 tools/sec/new_hosts.py
"""
import re
import sys
from urllib.parse import urlsplit

ALLOW = {"odoo.com", "www.odoo.com", "apps.odoo.com", "github.com", "www.w3.org",
         "localhost", "127.0.0.1"}
# Адреса — до пробілу, лапки чи дужки; authority закінчується на / ? # (так розбирає urlsplit).
# Квадратні дужки дозволені — це IPv6-літерал: https://[2001:db8::1]/, https://u@[::1]:8069/.
_URL_CH = r"""[^\s"'<>(){}`\[\]]"""
URL_RE = re.compile(r"https?://" + _URL_CH + r"*(?:\[[^\s\]\"'<>]*\]" + _URL_CH + r"*)?", re.I)


def host_of(url):
    """hostname у нижньому регістрі або None, якщо authority не розбирається.

    '\\' в authority клієнти читають по-різному: браузер і urllib3 — як '/'
    (https://evil.example\\@www.odoo.com -> evil.example), urllib.parse — як userinfo
    (https://www.odoo.com\\@evil.example -> evil.example). Тому така адреса вважається
    нерозбірною, тобто новою, в обох напрямках.
    """
    authority = re.split(r"[/?#]", url.split("://", 1)[1], maxsplit=1)[0]
    if "\\" in authority:
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
        parts.port  # noqa: B018 — ValueError на кривому порті
    except ValueError:
        return None
    return host.rstrip(".") if host else None


def new_hosts(lines):
    found, in_hunk = set(), False
    for line in lines:
        # "+++ b/шлях" — заголовок файлу лише до першого @@; доданий рядок "++ x" теж дає "+++ x".
        if line.startswith("diff --git "):
            in_hunk = False
            continue
        if line.startswith("@@"):
            in_hunk = True
            continue
        if not in_hunk or not line.startswith("+"):
            continue
        for url in URL_RE.findall(line):
            host = host_of(url)
            if host is None:
                found.add(url.lower())
            elif host not in ALLOW:
                found.add(host)
    return sorted(found)


if __name__ == "__main__":
    print(" ".join(new_hosts(sys.stdin.read().splitlines())))
