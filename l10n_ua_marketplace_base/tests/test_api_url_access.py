"""#774: адресу API маркетплейсу (куди йдуть ключі) задає лише адміністратор."""

from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged

BACKEND = 'odoo.addons.l10n_ua_marketplace_base.models.marketplace_backend.MarketplaceBackend'
EVIL = 'https://attacker.example/api'
DEFAULT = 'https://api.marketplace.example/v1'


@tagged('post_install', '-at_install')
class TestMarketplaceApiUrlAccess(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.manager = cls.env['res.users'].create({
            'name': 'Marketplace Manager 774',
            'login': 'mp_manager_774',
            'group_ids': [(6, 0, [
                cls.env.ref('base.group_user').id,
                cls.env.ref('l10n_ua_marketplace_base.group_marketplace_manager').id,
            ])],
        })
        cls.backend = cls.env['marketplace.backend'].create({
            'name': 'Backend 774',
            'marketplace_type': 'rozetka',
            'api_url': 'https://api.seller.rozetka.com.ua',
        })
        cls.Backend = cls.env['marketplace.backend'].with_user(cls.manager)

    def test_manager_cannot_set_custom_url(self):
        backend = self.backend.with_user(self.manager)
        with self.assertRaises(AccessError):
            backend.write({'api_url': EVIL})
        with self.assertRaises(AccessError):
            self.Backend.create({
                'name': 'Evil', 'marketplace_type': 'rozetka', 'api_url': EVIL,
            })
        self.assertEqual(self.backend.api_url, 'https://api.seller.rozetka.com.ua')

    def test_manager_other_fields_and_unchanged_url(self):
        backend = self.backend.with_user(self.manager)
        backend.write({'name': 'Renamed'})
        backend.write({'name': 'Renamed 2', 'api_url': self.backend.api_url})
        self.assertEqual(self.backend.name, 'Renamed 2')
        new = self.Backend.create({'name': 'No URL', 'marketplace_type': 'rozetka'})
        self.assertFalse(new.api_url)

    def test_manager_can_clear_url(self):
        """Порожня адреса = типова адреса модуля, ключі туди можна."""
        self.backend.with_user(self.manager).write({'api_url': False})
        self.assertFalse(self.backend.api_url)

    def test_manager_can_set_module_default(self):
        with patch(f'{BACKEND}._marketplace_default_api_urls', return_value={DEFAULT}):
            self.backend.with_user(self.manager).write({'api_url': DEFAULT})
            new = self.Backend.create({
                'name': 'Default', 'marketplace_type': 'prom', 'api_url': DEFAULT,
            })
        self.assertEqual(self.backend.api_url, DEFAULT)
        self.assertEqual(new.api_url, DEFAULT)

    def test_admin_can_set_custom_url(self):
        admin = self.env.ref('base.user_admin')
        self.backend.with_user(admin).write({'api_url': EVIL})
        self.assertEqual(self.backend.api_url, EVIL)

    def test_form_url_readonly_for_manager(self):
        view_id = self.env.ref('l10n_ua_marketplace_base.marketplace_backend_view_form').id
        manager_arch = self.Backend.get_view(view_id, 'form')['arch']
        self.assertEqual(manager_arch.count('name="api_url"'), 1)
        self.assertRegex(manager_arch, r'<field name="api_url"[^>]*readonly="1"')
        admin_arch = self.env['marketplace.backend'].with_user(
            self.env.ref('base.user_admin')).get_view(view_id, 'form')['arch']
        self.assertEqual(admin_arch.count('name="api_url"'), 1)
        self.assertNotRegex(admin_arch, r'<field name="api_url"[^>]*readonly="1"')
