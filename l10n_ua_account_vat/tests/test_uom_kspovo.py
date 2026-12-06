"""#799: код КСПОВО редагується з інтерфейсу, формат 4 цифри, ПН без коду — зауваження."""
from datetime import date
from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, TransactionCase, tagged

from .common_pn import set_pn_requisites


@tagged('post_install', '-at_install')
class TestUomKspovo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.sudo().group_ids |= cls.env.ref('l10n_ua_account_base.group_ua_user')
        cls.company = cls.env.company
        cls.company.write({'l10n_ua_is_vat_payer': True, 'l10n_ua_vat_ipn': '123456789012'})
        set_pn_requisites(cls.env, cls.company)
        cls.buyer = cls.env['res.partner'].create({
            'name': 'ТОВ «Покупець»', 'is_company': True, 'ipn': '987654321098', 'edrpou': '87654300'})
        cls.kg = cls.env.ref('uom.product_uom_kgm')
        cls.uom = cls.env['uom.uom'].create({'name': 'Тестова одиниця 799'})

    def test_form_field_editable(self):
        """Кейс 1: поле є у формі й зберігається через Form()."""
        arch = self.env['uom.uom'].get_view(self.env.ref('uom.product_uom_form_view').id, 'form')['arch']
        self.assertIn('l10n_ua_kspovo_code', arch)
        with Form(self.uom) as form:
            form.l10n_ua_kspovo_code = '0134'
        self.assertEqual(self.uom.l10n_ua_kspovo_code, '0134')

    def test_form_from_product(self):
        """Кейс 2: з картки товару назва readonly (як у ядрі), а код — редагується."""
        uom = self.uom.with_context(product_ids=[1])
        with Form(uom, view='uom.product_uom_form_view') as form:
            self.assertTrue(form._get_modifier('name', 'readonly'))
            self.assertFalse(form._get_modifier('l10n_ua_kspovo_code', 'readonly'))
            form.l10n_ua_kspovo_code = '0123'
        self.assertEqual(self.uom.l10n_ua_kspovo_code, '0123')

    def test_list_column(self):
        """Кейс 3: колонка у списку лишається."""
        arch = self.env['uom.uom'].get_view(self.env.ref('uom.product_uom_tree_view').id, 'list')['arch']
        self.assertIn('l10n_ua_kspovo_code', arch)

    def test_code_format(self):
        """Кейс 4: рівно 4 цифри або порожньо (тип DGI4lz XSD)."""
        for code in ('0134', '0101', '2009', False, ''):
            self.uom.l10n_ua_kspovo_code = code
        for code in ('AB', '134', ' 0134', '01 3', 'A134'):
            with self.assertRaisesRegex(ValidationError, '4 цифри'), self.env.cr.savepoint():
                self.uom.l10n_ua_kspovo_code = code

    def test_fill_keeps_manual_code(self):
        """Кейс 5 (частина): автозаповнення не перезаписує введене вручну."""
        self.kg.l10n_ua_kspovo_code = '0302'
        self.env['uom.uom']._l10n_ua_fill_kspovo_codes()
        self.assertEqual(self.kg.l10n_ua_kspovo_code, '0302')

    def _pn(self, lines):
        return self.env['l10n_ua.tax.invoice'].create({
            'doc_type': 'pn', 'invoice_type': 'issued', 'number': '2026/0000799', 'date': date(2026, 12, 5),
            'partner_id': self.buyer.id, 'company_id': self.company.id,
            'line_ids': [(0, 0, line) for line in lines]})

    def test_pn_line_without_code(self):
        """Кейс 7: рядок з одиницею без коду — зауваження з номером рядка; послуга без одиниці — ні."""
        pn = self._pn([
            {'name': 'Пшениця', 'uktzed_code': '1001990000', 'quantity': 1, 'uom_id': self.kg.id,
             'price_unit': 10, 'vat_rate': '20'},
            {'name': 'Пісок', 'uktzed_code': '2505100000', 'quantity': 2, 'uom_id': self.uom.id,
             'price_unit': 10, 'vat_rate': '20'},
            {'name': 'Послуга', 'dkpp_code': '01.63.10-00.00', 'quantity': 1, 'price_unit': 10, 'vat_rate': '20'},
        ])
        with self.assertRaisesRegex(UserError, 'рядок 2: одиниця «Тестова одиниця 799» без коду КСПОВО'):
            pn.action_generate_xml()
        self.assertFalse(pn.file_xml)
        self.uom.l10n_ua_kspovo_code = '0134'
        pn.action_generate_xml()
        self.assertTrue(pn.file_xml)

    def test_pn_line_invalid_legacy_code(self):
        """Кейс 7: невалідний код зі старої бази (до constrains) теж ловиться."""
        with patch.object(type(self.uom), '_validate_fields', lambda *args, **kwargs: None):
            self.uom.l10n_ua_kspovo_code = 'AB'
        pn = self._pn([{'name': 'Пісок', 'uktzed_code': '2505100000', 'quantity': 2, 'uom_id': self.uom.id,
                        'price_unit': 10, 'vat_rate': '20'}])
        with self.assertRaisesRegex(UserError, 'рядок 1'):
            pn.action_generate_xml()

    def test_search_filter_without_code(self):
        """Кейс 9: фільтр «Без коду КСПОВО»."""
        arch = self.env['uom.uom'].get_view(self.env.ref('uom.uom_uom_view_search').id, 'search')['arch']
        self.assertIn('l10n_ua_no_kspovo', arch)
        found = self.env['uom.uom'].search([('l10n_ua_kspovo_code', '=', False)])
        self.assertIn(self.uom, found)
        self.assertNotIn(self.kg, found)
