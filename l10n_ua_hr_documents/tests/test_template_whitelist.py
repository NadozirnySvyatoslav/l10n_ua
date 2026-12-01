"""HR order templates pass a whitelist before they are saved or rendered.

Even an administrator cannot store, and the wizard does not render, a
template that reaches the ORM (sudo(), env, write(), t-call, ...). The
templates shipped with the module stay valid.
"""

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from ..models.hr_order_template import TEMPLATE_CALLS, TEMPLATE_METHODS
from ..tools.safe_template import check_template

UNSAFE = [
    '<p t-esc="employee.sudo().name"/>',
    '<p t-esc="env[\'res.users\'].search([])"/>',
    '<p t-esc="employee.env"/>',
    '<p t-esc="order.write({\'name\': \'x\'})"/>',
    '<p t-esc="order._cr"/>',
    '<p t-esc="employee.__class__"/>',
    '<t t-call="web.external_layout"/>',
    '<p t-raw="employee.name"/>',
    '<p t-attf-class="{{employee.unlink()}}"/>',
    # a helper rebound to a record method (QA, GHSA-w5xc)
    '<t t-set="format_date" t-value="employee.action_archive"/>'
    '<t t-esc="format_date()"/>',
    '<t t-foreach="[employee.unlink]" t-as="month_name">'
    '<t t-esc="month_name()"/></t>',
    '<t t-set="len" t-value="\'{0.env.cr.dbname}\'.format"/>'
    '<t t-esc="len(employee)"/>',
    '<t t-set="env" t-value="1"/>',
    '<p t-esc="\'{0.env}\'.format_map(employee)"/>',
]


@tagged('post_install', '-at_install')
class TestOrderTemplateWhitelist(TransactionCase):

    def test_module_templates_pass(self):
        templates = self.env['hr.order.template'].with_context(
            active_test=False).search([])
        self.assertTrue(templates)
        for tpl in templates:
            for text in (tpl.subject, tpl.body):
                if text:
                    check_template(text, TEMPLATE_CALLS, TEMPLATE_METHODS)

    def test_unsafe_template_is_not_saved(self):
        tpl = self.env['hr.order.template'].create({
            'name': 'Whitelist test', 'order_type': 'other', 'body': '<p>ok</p>',
        })
        for body in UNSAFE:
            with self.subTest(body=body), self.assertRaises(ValidationError):
                tpl.write({'body': body})
        with self.assertRaises(ValidationError):
            tpl.write({'subject': '<t t-esc="employee.sudo()"/>'})

    def test_unsafe_template_is_not_rendered(self):
        wizard = self.env['hr.order.template.wizard']
        for body in UNSAFE:
            with self.subTest(body=body), self.assertRaises(UserError):
                wizard._render_qweb(body, {})

    def test_rebound_helper_does_not_run(self):
        employee = self.env['hr.employee'].create({'name': 'Rebind Victim'})
        body = ('<t t-set="format_date" t-value="employee.action_archive"/>'
                '<t t-out="format_date()"/>')
        with self.assertRaises(UserError):
            self.env['hr.order.template.wizard']._render_qweb(
                body, {'employee': employee})
        self.assertTrue(employee.active)

    def test_safe_template_is_rendered(self):
        employee = self.env['hr.employee'].create({'name': 'Whitelist Employee'})
        html = self.env['hr.order.template.wizard']._render_qweb(
            '<p><t t-out="employee.name"/>, <t t-out="len(\'abc\')"/></p>',
            {'employee': employee})
        self.assertIn('Whitelist Employee, 3', html)
