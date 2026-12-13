"""ЄСВ — додаток 1 до декларації ЄП: рахується лише з галочкою."""

import base64
import importlib.util
import os

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .test_declaration_import import Q1, f0103309


@tagged('post_install', '-at_install')
class TestEsvAnnex(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.group = cls.env['l10n_ua.fop.group'].search([('code', '=', '3')], limit=1)
        cls.f0103309 = cls.env['l10n_ua.tax.document.type'].search([('code', '=', 'F0103309')])

    def _declaration(self, **vals):
        return self.env['l10n_ua.fop.declaration'].create({
            'year': 2026, 'period': 'h1', 'fop_group_id': self.group.id,
            'company_id': self.env.company.id, 'total_income': 1_434_788.50, **vals})

    def _import(self, xml):
        doc = self.env['l10n_ua.tax.document'].create({
            'name': 'Декларація', 'document_type_id': self.f0103309.id,
            'company_id': self.env.company.id, 'source': 'cabinet',
            'file_xml': base64.b64encode(xml).decode(),'file_xml_name': 'd.xml'})
        doc._l10n_ua_after_import()
        return self.env['l10n_ua.fop.declaration'].search([('tax_document_id', '=', doc.id)])

    def test_without_annex_no_esv(self):
        decl = self._declaration()
        self.assertFalse(decl.esv_annex)
        self.assertEqual(decl.esv_amount, 0.0)
        self.assertAlmostEqual(decl.total_payable, decl.single_tax + decl.military_levy, places=2)

    def test_with_annex_esv_counts(self):
        decl = self._declaration(esv_annex=True)
        self.assertGreater(decl.esv_amount, 0.0)
        self.assertAlmostEqual(
            decl.total_payable, decl.single_tax + decl.esv_amount + decl.military_levy, places=2)
        decl.state = 'calculated'
        with self.assertRaises(UserError):
            decl.action_generate_xml()  # додаток 1 Odoo ще не формує

    def test_imported_without_hd1(self):
        decl = self._import(f0103309(**Q1))
        self.assertFalse(decl.esv_annex)
        self.assertEqual(decl.esv_amount, 0.0)

    def test_imported_with_hd1(self):
        xml = f0103309(**Q1).replace(b'<HZY>', b'<HD1>1</HD1>\n<HZY>')
        decl = self._import(xml)
        self.assertTrue(decl.esv_annex)

    @staticmethod
    def _with_linked(xml, c_doc_sub):
        doc = ('<LINKED_DOCS><DOC NUM="1" TYPE="1"><C_DOC>F01</C_DOC>'
               f'<C_DOC_SUB>{c_doc_sub}</C_DOC_SUB><C_DOC_VER>9</C_DOC_VER>'
               f'<FILENAME>x_F01{c_doc_sub}09.xml</FILENAME></DOC></LINKED_DOCS>\n')
        return xml.replace(b'<D_FILL>', doc.encode() + b'<D_FILL>')

    def test_linked_annex_1_means_esv(self):
        data = self.env['l10n_ua.fop.declaration']._parse_f0103309(
            self._with_linked(f0103309(**Q1), '331'))
        self.assertTrue(data['esv_annex'])

    def test_linked_annex_2_is_not_esv(self):
        # Додаток 2 (F0133209) — не ЄСВ; раніше будь-який LINKED_DOCS вмикав ЄСВ.
        data = self.env['l10n_ua.fop.declaration']._parse_f0103309(
            self._with_linked(f0103309(**Q1), '332'))
        self.assertFalse(data['esv_annex'])

    def test_migration_keeps_filed_amounts(self):
        """Міграція 3.5.0: у поданих/прийнятих сумах — як подано, змінюється лише ознака."""
        path = os.path.join(os.path.dirname(__file__), '..', 'migrations', '20.0.3.5.0',
                            'post-migrate.py')
        spec = importlib.util.spec_from_file_location('l10n_ua_fop_mig_3_5_0', path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)

        accepted = self._import(f0103309(**Q1).replace(b'<HZY>', b'<HD1>1</HD1>\n<HZY>'))
        draft = self._declaration(esv_annex=True)
        # Стан до міграції: старий код рахував ЄСВ у кожній декларації, а в прийнятій
        # ознаки ще не було. Суми в базі — як тоді збережено.
        filed = {'esv_base': 12345.0, 'esv_amount': 2715.9, 'total_payable': 44715.9}
        self.env.flush_all()
        self.env.cr.execute(
            'UPDATE l10n_ua_fop_declaration SET esv_annex = false, esv_base = %s, '
            'esv_amount = %s, total_payable = %s WHERE id IN %s',
            (filed['esv_base'], filed['esv_amount'], filed['total_payable'],
             (accepted.id, draft.id)))
        self.env.cr.execute(
            'UPDATE l10n_ua_fop_declaration SET esv_annex = true WHERE id = %s', (draft.id,))
        self.env.invalidate_all()

        migration.migrate(self.env.cr, '20.0.3.4.0')
        self.env.invalidate_all()

        self.assertEqual(accepted.state, 'accepted')
        self.assertTrue(accepted.esv_annex)
        for fname, value in filed.items():
            self.assertAlmostEqual(accepted[fname], value, places=2, msg=fname)
        # Чернетка перерахована за поточними правилами.
        self.assertNotAlmostEqual(draft.esv_amount, filed['esv_amount'], places=2)
        self.assertAlmostEqual(
            draft.total_payable, draft.single_tax + draft.esv_amount + draft.military_levy,
            places=2)

    def test_annex_locked_after_filing(self):
        decl = self._declaration(state='accepted')
        with self.assertRaises(UserError):
            decl.esv_annex = True
