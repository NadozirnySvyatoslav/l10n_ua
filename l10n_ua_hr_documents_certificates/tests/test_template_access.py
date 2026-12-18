"""Only system administrators may edit certificate template text.

hr.certificate.type.template_body is rendered with QWeb, whose expressions
are Python: an HR manager able to edit it could run code on the server.
The other fields of the type stay editable by HR managers.
"""

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestCertificateTemplateAccess(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hr_manager = cls.env['res.users'].create({
            'name': 'HR UA Manager (template test)',
            'login': 'hr_ua_manager_tpl_test',
            'group_ids': [(6, 0, [
                cls.env.ref('base.group_user').id,
                cls.env.ref('hr.group_hr_user').id,
                cls.env.ref('l10n_ua_hr_base.group_hr_ua_manager').id,
            ])],
        })
        cls.admin = cls.env['res.users'].create({
            'name': 'Admin (cert template test)',
            'login': 'admin_cert_tpl_test',
            'group_ids': [(6, 0, [
                cls.env.ref('base.group_user').id,
                cls.env.ref('base.group_system').id,
                cls.env.ref('l10n_ua_hr_base.group_hr_ua_manager').id,
            ])],
        })
        cls.cert_type = cls.env['hr.certificate.type'].create({
            'name': 'Template access test',
            'code': 'TPL_ACC',
            'template_body': '<p>Body</p>',
        })

    def test_hr_manager_cannot_write_template_body(self):
        ct = self.cert_type.with_user(self.hr_manager)
        with self.assertRaises(AccessError):
            ct.write({'template_body': '<p t-esc="1+1"/>'})

    def test_hr_manager_cannot_create_with_template_body(self):
        with self.assertRaises(AccessError):
            self.env['hr.certificate.type'].with_user(self.hr_manager).create({
                'name': 'Injected',
                'code': 'INJ',
                'template_body': '<p t-esc="1+1"/>',
            })

    def test_hr_manager_cannot_translate_template_body(self):
        ct = self.cert_type.with_user(self.hr_manager)
        with self.assertRaises(AccessError):
            ct.update_field_translations('template_body', {'uk_UA': '<p t-esc="1+1"/>'})

    def test_hr_manager_can_edit_other_fields(self):
        ct = self.cert_type.with_user(self.hr_manager)
        ct.write({'description': 'Updated by HR'})
        self.assertEqual(ct.description, 'Updated by HR')

    def test_admin_can_edit_template_body(self):
        ct = self.cert_type.with_user(self.admin)
        ct.write({'template_body': '<p>New body</p>'})
        self.assertIn('New body', ct.template_body)
