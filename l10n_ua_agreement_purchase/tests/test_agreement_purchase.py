from odoo.tests import Form, TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval


@tagged('post_install', '-at_install')
class TestAgreementPurchase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Agreement = cls.env['l10n_ua.agreement']
        cls.vendor = cls.env['res.partner'].create({'name': 'ТОВ Постачальник', 'is_company': True})
        cls.contact = cls.env['res.partner'].create({
            'name': 'Олена Коваль', 'parent_id': cls.vendor.id})
        cls.other_vendor = cls.env['res.partner'].create({'name': 'ФОП Інший', 'is_company': True})
        cls.purchase_type = cls.env.ref('l10n_ua_agreement.agreement_type_purchase')
        cls.agreement = cls.Agreement.create({
            'code': 'ДП-1', 'name': 'Договір поставки',
            'partner_id': cls.vendor.id,
            'agreement_type_id': cls.purchase_type.id,
        })
        cls.agreement.action_to_sign()
        cls.agreement.action_mark_signed()
        cls.product = cls.env['product.product'].create({
            'name': 'Комплектуючі', 'type': 'consu', 'standard_price': 100.0})

    def _po(self, **vals):
        return self.env['purchase.order'].create({
            'partner_id': self.contact.id,
            'order_line': [(0, 0, {
                'product_id': self.product.id, 'product_qty': 2, 'price_unit': 100.0})],
            **vals,
        })

    def _selectable(self, po):
        """Договори, які веб-клієнт запропонує в полі (домен поля — рядок)."""
        domain = safe_eval(po._fields['l10n_ua_agreement_id'].domain, {
            'l10n_ua_commercial_partner_id': po.l10n_ua_commercial_partner_id.id,
            'company_id': po.company_id.id,
        })
        return self.Agreement.search(domain)

    def test_domain_only_vendor_purchase_agreements(self):
        sale_agreement = self.Agreement.create({
            'code': 'ДГ-1', 'name': 'Договір продажу', 'partner_id': self.vendor.id,
            'direction': 'sale'})
        sale_agreement.action_to_sign()
        draft = self.Agreement.create({
            'code': 'ДП-2', 'name': 'Чернетка', 'partner_id': self.vendor.id,
            'agreement_type_id': self.purchase_type.id})
        foreign = self.Agreement.create({
            'code': 'ДП-3', 'name': 'Чужий', 'partner_id': self.other_vendor.id,
            'agreement_type_id': self.purchase_type.id})
        foreign.action_to_sign()
        selectable = self._selectable(self._po())
        self.assertIn(self.agreement, selectable)
        self.assertNotIn(sale_agreement, selectable)
        self.assertNotIn(draft, selectable)
        self.assertNotIn(foreign, selectable)

    def test_form_sets_agreement(self):
        with Form(self.env['purchase.order']) as form:
            form.partner_id = self.contact
            form.l10n_ua_agreement_id = self.agreement
            with form.order_line.new() as line:
                line.product_id = self.product
        po = form.save()
        self.assertEqual(po.l10n_ua_agreement_id, self.agreement)
        self.assertEqual(self.agreement.purchase_order_count, 1)
        action = self.agreement.action_view_purchase_orders()
        self.assertEqual(self.env['purchase.order'].search(action['domain']), po)

    def test_not_copied(self):
        po = self._po(l10n_ua_agreement_id=self.agreement.id)
        self.assertFalse(po.copy().l10n_ua_agreement_id)

    def test_vendor_bill_gets_agreement(self):
        po = self._po(l10n_ua_agreement_id=self.agreement.id)
        vals = po._prepare_invoice()
        if 'l10n_ua_agreement_id' in self.env['account.move']._fields:
            self.assertEqual(vals.get('l10n_ua_agreement_id'), self.agreement.id)
            po.button_confirm()
            po.order_line.qty_received = 2
            po.action_create_invoice()
            self.assertEqual(po.invoice_ids.l10n_ua_agreement_id, self.agreement)
        else:
            self.assertNotIn('l10n_ua_agreement_id', vals)
