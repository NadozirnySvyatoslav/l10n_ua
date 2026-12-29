from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestEmployeePrivateFields(TransactionCase):
    """Users outside HR read hr.employee through the public profile. A stored
    field without groups gets into the prefetch and breaks every such read,
    e.g. the calendar (res.partner.get_worklocation)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, 'plain_employee_reader', groups='base.group_user')
        cls.employee = cls.env['hr.employee'].create({
            'name': 'Тест Працівник', 'user_id': cls.user.id, 'rnokpp': '1234567899'})
        cls.env.flush_all()
        cls.env.invalidate_all()

    def test_plain_user_reads_public_part(self):
        employee = self.env['hr.employee'].with_user(self.user).search([('id', '=', self.employee.id)])
        self.assertEqual(employee.name, 'Тест Працівник')

    def test_plain_user_cannot_read_private_part(self):
        employee = self.employee.with_user(self.user)
        for name in ('rnokpp', 'passport_series', 'military_status', 'disability_group'):
            with self.assertRaises(AccessError):
                employee.read([name])

    def test_own_fields_are_restricted(self):
        public = self.env['hr.employee.public']._fields
        unprotected = [
            name for name, field in self.env['hr.employee']._fields.items()
            if (field._module or '').startswith('l10n_ua') and field.store
            and name not in public and not field.groups]
        self.assertFalse(unprotected)
