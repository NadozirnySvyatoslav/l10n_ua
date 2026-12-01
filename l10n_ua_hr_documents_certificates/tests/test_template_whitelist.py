"""Certificate templates pass a whitelist before they are saved or rendered.

Even an administrator cannot store, and a certificate does not render, a
template that reaches the ORM (sudo(), env, write(), t-call, ...). The
templates shipped with the module stay valid.
"""

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from ..models.hr_certificate_type import TEMPLATE_CALLS, TEMPLATE_METHODS
from ..tools.safe_template import check_template

UNSAFE = [
    '<p t-esc="employee.sudo().name"/>',
    '<p t-esc="env[\'res.users\'].search([])"/>',
    '<p t-esc="company.env"/>',
    '<p t-esc="certificate.write({\'body\': \'x\'})"/>',
    '<p t-esc="certificate._cr"/>',
    '<p t-esc="employee.__class__"/>',
    '<t t-call="web.external_layout"/>',
    '<p t-raw="employee.name"/>',
    '<p t-attf-class="{{employee.unlink()}}"/>',
    # a helper rebound to a record method (QA, GHSA-w5xc)
    '<t t-set="format_date" t-value="employee.action_archive"/>'
    '<t t-esc="format_date()"/>',
    '<t t-foreach="[employee.unlink]" t-as="amount_to_words">'
    '<t t-esc="amount_to_words()"/></t>',
    '<t t-set="format_money" t-value="\'{0.env.cr.dbname}\'.format"/>'
    '<t t-esc="format_money(employee)"/>',
    '<t t-set="env" t-value="1"/>',
    '<p t-esc="\'{0.env}\'.format_map(employee)"/>',
]


@tagged('post_install', '-at_install')
class TestCertificateTemplateWhitelist(TransactionCase):

    def test_module_templates_pass(self):
        types = self.env['hr.certificate.type'].with_context(
            active_test=False).search([('template_body', '!=', False)])
        self.assertTrue(types)
        for ct in types:
            check_template(ct.template_body, TEMPLATE_CALLS, TEMPLATE_METHODS)

    def test_unsafe_template_is_not_saved(self):
        ct = self.env['hr.certificate.type'].create({
            'name': 'Whitelist test', 'code': 'WL_TEST', 'template_body': '<p>ok</p>',
        })
        for body in UNSAFE:
            with self.subTest(body=body), self.assertRaises(ValidationError):
                ct.write({'template_body': body})

    def test_unsafe_template_is_not_rendered(self):
        certificate = self.env['hr.certificate'].new({})
        for body in UNSAFE:
            with self.subTest(body=body), self.assertRaises(UserError):
                certificate._render_template(body)
