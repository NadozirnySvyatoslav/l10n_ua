{
    'name': 'Ukraine - Supplier Prices SFTP Fetcher',
    'version': '20.0.1.0.1',
    'category': 'Purchases/Localization',
    'summary': 'SFTP fetcher для імпорту прайсів постачальників',
    'description': """
SFTP fetcher extension for l10n_ua_supplier_prices_base.

Додає тип 'sftp' у fetcher_type на supplier.price.source.

Connection config (JSON на source):
{
  "host": "sftp.supplier.com",         # обов'язково
  "port": 22,
  "username": "...",                    # обов'язково
  "password": "...",                    # або private_key / key_file
  "private_key": "-----BEGIN OPENSSH PRIVATE KEY-----\\n...",  # текст ключа
  "key_file": "supplier.pem",          # лише в каталозі з параметра (нижче)
  "key_passphrase": "...",             # для зашифрованого ключа
  "remote_path": "/exports/latest.xlsx",  # обов'язково
  "host_key": "ssh-ed25519 AAAA..."    # ключ сервера, якщо його немає в known_hosts
}

Безпека (#774):
- невідомий ключ сервера — завжди відмова (RejectPolicy); 'auto_add' і
  'warning' більше не приймаються — додайте "host_key";
- key_file — лише всередині каталогу з системного параметра
  l10n_ua_supplier_prices_sftp.key_dir (задає адміністратор); без параметра
  key_file вимкнено, використовуйте private_key;
- ключі з ~/.ssh і ssh-agent користувача Odoo не використовуються
  (look_for_keys=False, allow_agent=False).

connection_config бачать лише officer+ (#766).
""",
    'author': 'Svyatoslav Nadozirny',
    'website': 'https://1c-to-odoo.many2one.online',
    'license': 'LGPL-3',
    'depends': [
        'l10n_ua_supplier_prices_base',
    ],
    'external_dependencies': {'python': ['paramiko']},
    'data': [],
    'installable': True,
    'application': False,
    'auto_install': False,
    'price': 0,
    'currency': 'EUR',
}
