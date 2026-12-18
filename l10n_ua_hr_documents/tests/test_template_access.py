"""Only system administrators may edit HR order template text.

The template subject and body are rendered with QWeb, whose expressions are
Python: an HR manager able to edit them could run code on the server.
"""

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestOrderTemplateAccess(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hr_manager = cls.env['res.users'].create({
            'name': 'HR Manager (template test)',
            'login': 'hr_manager_tpl_test',
            'group_ids': [(6, 0, [
                cls.env.ref('base.group_user').id,
                cls.env.ref('hr.group_hr_manager').id,
            ])],
        })
        cls.admin = cls.env['res.users'].create({
            'name': 'Admin (template test)',
            'login': 'admin_tpl_test',
            'group_ids': [(6, 0, [
                cls.env.ref('base.group_user').id,
                cls.env.ref('base.group_system').id,
            ])],
        })
        cls.template = cls.env['hr.order.template'].create({
            'name': 'Template access test',
            'order_type': 'other',
            'subject': 'Subject',
            'body': '<p>Body</p>',
        })

    def test_hr_manager_can_read(self):
        tpl = self.template.with_user(self.hr_manager)
        self.assertEqual(tpl.subject, 'Subject')

    def test_hr_manager_cannot_write_body(self):
        tpl = self.template.with_user(self.hr_manager)
        with self.assertRaises(AccessError):
            tpl.write({'body': '<p t-esc="1+1"/>'})

    def test_hr_manager_cannot_write_subject(self):
        tpl = self.template.with_user(self.hr_manager)
        with self.assertRaises(AccessError):
            tpl.write({'subject': '<t t-esc="1+1"/>'})

    def test_hr_manager_cannot_create(self):
        with self.assertRaises(AccessError):
            self.env['hr.order.template'].with_user(self.hr_manager).create({
                'name': 'Injected',
                'order_type': 'other',
                'body': '<p t-esc="1+1"/>',
            })

    def test_hr_manager_cannot_translate_body(self):
        tpl = self.template.with_user(self.hr_manager)
        with self.assertRaises(AccessError):
            tpl.update_field_translations('body', {'uk_UA': '<p t-esc="1+1"/>'})

    def test_admin_can_edit(self):
        tpl = self.template.with_user(self.admin)
        tpl.write({'subject': 'New subject', 'body': '<p>New body</p>'})
        self.assertEqual(tpl.subject, 'New subject')
        new = self.env['hr.order.template'].with_user(self.admin).create({
            'name': 'Admin template',
            'order_type': 'other',
            'body': '<p>ok</p>',
        })
        self.assertTrue(new.exists())
