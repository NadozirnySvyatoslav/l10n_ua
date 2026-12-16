import io
import zipfile

from lxml import etree

from odoo.tests import TransactionCase, tagged

from ..tools.html_docx import html_to_docx

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def _document_xml(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = set(archive.namelist())
        assert {'[Content_Types].xml', '_rels/.rels', 'word/document.xml',
                'word/styles.xml', 'word/_rels/document.xml.rels'} <= names, names
        return etree.fromstring(archive.read('word/document.xml'))


def _text(root):
    return ''.join(root.itertext())


@tagged('post_install', '-at_install')
class TestAgreementPrint(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({
            'name': 'ТОВ «Замовник»', 'is_company': True, 'company_registry': '87654321',
            'city': 'Львів', 'street': 'вул. Городоцька, 5', 'zip': '79000'})
        services = cls.env.ref('l10n_ua_agreement.agreement_type_services')
        services.approval_step_ids.unlink()
        cls.agreement = cls.env['l10n_ua.agreement'].create({
            'name': 'Супровід 1С', 'partner_id': cls.partner.id,
            'agreement_type_id': services.id, 'amount_total': 12000,
            'our_signatory': 'директора Петренка Петра Петровича',
            'our_signature_name': 'Петро ПЕТРЕНКО',
        })
        cls.agreement.action_generate_content()
        cls.plain = cls.env['l10n_ua.agreement'].create({
            'name': 'Без тексту', 'partner_id': cls.partner.id, 'amount_total': 500,
        })
        cls.Wizard = cls.env['l10n_ua.agreement.print.wizard']

    def _wizard(self, records, **vals):
        return self.Wizard.with_context(
            active_model='l10n_ua.agreement', active_ids=records.ids).create(vals)

    def test_wizard_defaults_from_selection(self):
        wizard = self._wizard(self.agreement | self.plain)
        self.assertEqual(wizard.agreement_ids, self.agreement | self.plain)
        self.assertEqual((wizard.document, wizard.file_format), ('agreement', 'pdf'))
        self.assertFalse(wizard.has_text)
        action = self.agreement.action_print_act()
        self.assertEqual(action['res_model'], 'l10n_ua.agreement.print.wizard')
        self.assertEqual(action['context']['default_document'], 'act')

    def test_pdf_uses_report_on_a4(self):
        wizard = self._wizard(self.agreement, document='act')
        self.assertEqual(wizard._report(), self.env.ref('l10n_ua_agreement.action_report_agreement_act'))
        action = wizard.action_print()
        # Без wkhtmltopdf у тестовому оточенні Odoo повертає повідомлення замість звіту.
        if action.get('type') == 'ir.actions.report':
            self.assertEqual(action['report_name'], 'l10n_ua_agreement.report_agreement_act')
        for xmlid in ('action_report_agreement', 'action_report_agreement_act'):
            report = self.env.ref(f'l10n_ua_agreement.{xmlid}')
            self.assertEqual(report.paperformat_id.format, 'A4')
            self.assertEqual(report.paperformat_id.margin_left, 25)

    def test_docx_action_downloads(self):
        action = self._wizard(self.agreement, file_format='docx').action_print()
        self.assertEqual(action['type'], 'ir.actions.act_url')
        self.assertEqual(action['url'], f'/l10n_ua_agreement/docx/agreement/{self.agreement.id}')

    def test_docx_of_generated_text(self):
        data, filename = self.Wizard._render_docx('agreement', self.agreement)
        self.assertEqual(filename, f'{self.agreement.code.replace("/", "-")}.docx')
        root = _document_xml(data)
        text = _text(root)
        self.assertIn('ДОГОВІР ПРО НАДАННЯ ПОСЛУГ', text)
        self.assertIn('1. ПРЕДМЕТ ДОГОВОРУ', text)
        self.assertIn('в особі директора Петренка Петра Петровича', text)
        self.assertIn('Петро ПЕТРЕНКО', text)
        self.assertNotIn('.o_agr', text, 'CSS must not leak into the document')
        # Заголовки розділів — жирні й по центру; реквізити — таблиця без рамок.
        headings = [p for p in root.iter(f'{W}p') if 'ПРЕДМЕТ ДОГОВОРУ' in _text(p)]
        self.assertTrue(headings[0].find(f'.//{W}jc').get(f'{W}val') == 'center')
        self.assertIsNotNone(headings[0].find(f'.//{W}b'))
        self.assertTrue(root.findall(f'.//{W}tbl'))
        size = root.find(f'.//{W}pgSz')
        self.assertEqual((size.get(f'{W}w'), size.get(f'{W}h')), ('11906', '16838'))

    def test_docx_act_and_several_agreements(self):
        data, filename = self.Wizard._render_docx('act', self.agreement | self.plain)
        self.assertEqual(filename, 'agreements-act.docx')
        root = _document_xml(data)
        text = _text(root)
        self.assertEqual(text.count('АКТ НАДАНИХ ПОСЛУГ'), 2)
        self.assertIn('Найменування послуг', text)
        breaks = [b for b in root.iter(f'{W}br') if b.get(f'{W}type') == 'page']
        self.assertEqual(len(breaks), 1)
        # Таблиця послуг — з рамками.
        self.assertTrue(root.findall(f'.//{W}tblBorders'))

    def test_docx_of_standard_form(self):
        data, _name = self.Wizard._render_docx('agreement', self.plain)
        text = _text(_document_xml(data))
        self.assertIn('РЕКВІЗИТИ ТА ПІДПИСИ СТОРІН', text)
        self.assertIn('ТОВ «Замовник»', text)
        self.assertIn('79000, Львів, вул. Городоцька, 5', text)

    def test_converter_inline_and_lists(self):
        data = html_to_docx(
            '<p style="text-indent: 1.25cm">Перший <strong>жирний</strong> і <em>курсив</em>'
            '<br/>новий рядок &amp; символи &lt;&gt;</p>'
            '<ol><li>один</li><li><p>два</p></li></ol><ul><li>пункт</li></ul>')
        root = _document_xml(data)
        paragraphs = list(root.iter(f'{W}p'))
        self.assertEqual(paragraphs[0].find(f'.//{W}ind').get(f'{W}firstLine'), '708')
        self.assertIn('символи <>', _text(paragraphs[0]))
        self.assertIsNotNone(paragraphs[0].find(f'.//{W}br'))
        texts = [_text(p) for p in paragraphs]
        self.assertIn('1.\tодин', texts)
        self.assertIn('2.\tдва', texts)
        self.assertIn('•\tпункт', texts)
