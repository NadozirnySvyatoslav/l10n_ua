"""#799: код КСПОВО редагується з інтерфейсу, формат 4 цифри, ПН без коду — зауваження."""
import os
import re
from datetime import date
from unittest.mock import patch

from lxml import etree

from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, TransactionCase, tagged

from ..models.uom_uom import KSPOVO_CODE_RE, KSPOVO_CODES
from .common_pn import set_pn_requisites

SCHEMAS = os.path.join(os.path.dirname(__file__), 'schemas')

# Критерій 1 ч.2 (board/issue-799.md): коди звірені BA з ДК 011-96
EXPECTED_CODES = {
    'uom.product_uom_unit': '2009', 'uom.product_uom_kgm': '0301', 'uom.product_uom_gram': '0303',
    'uom.product_uom_ton': '0306', 'uom.product_uom_litre': '0138', 'uom.product_uom_millimeter': '0105',
    'uom.product_uom_cm': '0104', 'uom.product_uom_meter': '0101', 'uom.product_uom_km': '0102',
    'uom.product_uom_square_meter': '0123', 'uom.product_uom_cubic_meter': '0134',
    'uom.product_uom_milliliter': '0144', 'uom.product_uom_hour': '0175', 'uom.product_uom_minute': '0176',
    'uom.product_uom_day': '0174', 'uom.product_uom_kwh': '0415', 'uom.product_uom_dozen': '2136',
}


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
        arch = self.env['uom.uom'].get_view(self.env.ref('uom.uom_uom_view_form').id, 'form')['arch']
        self.assertIn('l10n_ua_kspovo_code', arch)
        with Form(self.uom) as form:
            form.l10n_ua_kspovo_code = '0134'
        self.assertEqual(self.uom.l10n_ua_kspovo_code, '0134')

    def test_form_from_product(self):
        """Кейс 2: з картки товару назва readonly (як у ядрі), а код — редагується."""
        uom = self.uom.with_context(product_ids=[1])
        with Form(uom, view='uom.uom_uom_view_form') as form:
            self.assertTrue(form._get_modifier('name', 'readonly'))
            self.assertFalse(form._get_modifier('l10n_ua_kspovo_code', 'readonly'))
            form.l10n_ua_kspovo_code = '0123'
        self.assertEqual(self.uom.l10n_ua_kspovo_code, '0123')

    def test_list_column(self):
        """Кейс 3: колонка у списку лишається."""
        arch = self.env['uom.uom'].get_view(self.env.ref('uom.uom_uom_view_list').id, 'list')['arch']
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

    def test_standard_uoms_have_codes(self):
        """Ч.2, критерій 1: після встановлення 17 стандартних одиниць мають коди ДК 011-96."""
        self.assertEqual(KSPOVO_CODES, EXPECTED_CODES)
        for xmlid, code in EXPECTED_CODES.items():
            self.assertEqual(self.env.ref(xmlid).l10n_ua_kspovo_code, code, xmlid)

    def test_pack_without_code(self):
        """Ч.2, критерій 2: «Pack of 6» без коду — обирає користувач."""
        pack = self.env.ref('uom.product_uom_pack_6', raise_if_not_found=False)
        if pack:
            self.assertFalse(pack.l10n_ua_kspovo_code)

    def test_all_codes_match_format(self):
        """Ч.2, критерій 6: усі коди словника — 4 цифри (тип DGI4lz)."""
        for xmlid, code in KSPOVO_CODES.items():
            self.assertTrue(re.fullmatch(KSPOVO_CODE_RE, code), xmlid)

    def test_update_fills_empty_keeps_manual(self):
        """Ч.2, критерій 3: -u на старій базі — порожні заповнюються, ручні лишаються."""
        m3 = self.env.ref('uom.product_uom_cubic_meter')
        hour = self.env.ref('uom.product_uom_hour')
        m3.l10n_ua_kspovo_code = '9999'
        hour.l10n_ua_kspovo_code = False
        self.env['uom.uom']._l10n_ua_fill_kspovo_codes()
        self.assertEqual(m3.l10n_ua_kspovo_code, '9999')
        self.assertEqual(hour.l10n_ua_kspovo_code, '0175')

    def test_fill_missing_xmlid(self):
        """Ч.2, критерій 5: видалена одиниця (немає xmlid) — автозаповнення не падає."""
        # Odoo 20: registry.clear_cache немає — замість видалення xmlid підкладаємо відсутній xmlid у словник
        with patch.dict(KSPOVO_CODES, {'uom.l10n_ua_test_799_deleted_uom': '0102'}):
            self.env['uom.uom']._l10n_ua_fill_kspovo_codes()

    def test_pn_hours_and_m3_xml(self):
        """Ч.2, критерій 4: ПН з «Hours» і «m³» без ручних кодів — XML без зауважень, G105_2S = 0175, 0134."""
        pn = self._pn([
            {'name': 'Монтаж', 'uktzed_code': '2505100000', 'quantity': 3,
             'uom_id': self.env.ref('uom.product_uom_hour').id, 'price_unit': 100, 'vat_rate': '20'},
            {'name': 'Пісок', 'uktzed_code': '2505100000', 'quantity': 2,
             'uom_id': self.env.ref('uom.product_uom_cubic_meter').id, 'price_unit': 10, 'vat_rate': '20'},
        ])
        pn.action_generate_xml()
        root = etree.fromstring(pn.file_xml.content)  # Odoo 20: Binary — об'єкт з .content
        etree.XMLSchema(etree.parse(os.path.join(SCHEMAS, 'J1201016.xsd'))).assertValid(root)
        codes = [el.text for el in root.find('DECLARBODY').findall('RXXXXG105_2S')]
        self.assertEqual(codes, ['0175', '0134'])

    def test_search_filter_without_code(self):
        """Кейс 9: фільтр «Без коду КСПОВО»."""
        arch = self.env['uom.uom'].get_view(self.env.ref('uom.uom_uom_view_search').id, 'search')['arch']
        self.assertIn('l10n_ua_no_kspovo', arch)
        found = self.env['uom.uom'].search([('l10n_ua_kspovo_code', '=', False)])
        self.assertIn(self.uom, found)
        self.assertNotIn(self.kg, found)
