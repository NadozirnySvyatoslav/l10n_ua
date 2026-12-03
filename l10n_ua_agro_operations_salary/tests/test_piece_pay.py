from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.l10n_ua_agro_operations.tests.common import AgroOperationsTestCase


@tagged('post_install', '-at_install')
class TestAgroPiecePay(AgroOperationsTestCase):

    def test_piece_entries_follow_work_order(self):
        order = self._order(self.op_sow)
        order.action_done()
        entry = self.env['hr.piece.work.entry'].search([('l10n_ua_agro_worker_id.order_id', '=', order.id)])
        self.assertEqual(entry.employee_id, self.operator)
        self.assertEqual(entry.quantity, 60.0)
        self.assertEqual(entry.unit_rate, 90.0)
        self.assertEqual(entry.amount, 5400.0)
        self.assertEqual(entry.date, order.date)
        order.action_cancel()
        self.assertFalse(entry.exists())

    def _user(self, login, groups):
        return self.env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login,
            'company_id': self.env.company.id, 'company_ids': [(6, 0, self.env.company.ids)],
            'group_ids': [(6, 0, [self.env.ref(g).id for g in groups])],
        })

    def test_custom_rate_needs_hr_officer(self):
        """#774: a field user cannot pay through sudo() more than the catalogue rate."""
        field_user = self._user('agro_774', ['base.group_user', 'l10n_ua_agro_base.group_ua_agro_user'])
        officer = self._user('hr_774', ['base.group_user', 'l10n_ua_agro_base.group_ua_agro_user',
                                        'l10n_ua_hr_base.group_hr_ua_officer'])
        order = self._order(self.op_sow)
        order.with_user(field_user)._check_piece_rates()  # catalogue rate 90 - allowed
        order.worker_ids.rate = 9000.0
        # the own error, not the AccessError of reading hr.employee (QA 03.12)
        with self.assertRaisesRegex(AccessError, 'piece rate 9000'):
            order.with_user(field_user)._check_piece_rates()
        with self.assertRaisesRegex(AccessError, 'piece rate 9000'):
            order.with_user(field_user).action_done()
        self.assertEqual(order.state, 'draft')
        order.with_user(officer)._check_piece_rates()

    def test_catalogue_rate_needs_hr_officer(self):
        """#774: an agro manager cannot move the bypass to the catalogue rate."""
        manager = self._user('agro_mgr_774', ['base.group_user', 'l10n_ua_agro_base.group_ua_agro_manager'])
        officer = self._user('hr_mgr_774', ['base.group_user', 'l10n_ua_agro_base.group_ua_agro_manager',
                                            'l10n_ua_hr_base.group_hr_ua_officer'])
        op = self.op_sow.with_user(manager)
        op.write({'name': 'Sowing 774', 'fuel_norm': 7.0})  # other fields - allowed
        op.write({'piece_rate': self.op_sow.piece_rate})  # same rate - allowed
        with self.assertRaisesRegex(AccessError, 'HR officer'):
            op.write({'piece_rate': 9000.0})
        with self.assertRaisesRegex(AccessError, 'HR officer'):
            self.env['l10n_ua.agro.operation.type'].with_user(manager).create(
                {'name': 'Bypass 774', 'piece_rate': 9000.0})
        self.env['l10n_ua.agro.operation.type'].with_user(manager).create({'name': 'No rate 774'})
        self.op_sow.with_user(officer).write({'piece_rate': 95.0})
        self.assertEqual(self.op_sow.piece_rate, 95.0)

    def test_stale_draft_rate_hint(self):
        """#774: a draft made before the catalogue change tells how to fix the rate."""
        field_user = self._user('agro_old_774', ['base.group_user', 'l10n_ua_agro_base.group_ua_agro_user'])
        order = self._order(self.op_sow)
        self.assertEqual(order.worker_ids.rate, 90.0)  # computed and stored with the old rate
        self.env.flush_all()
        self.op_sow.piece_rate = 95.0
        self.assertEqual(order.worker_ids.rate, 90.0)
        with self.assertRaisesRegex(AccessError, 'set the line rate to 95'):
            order.with_user(field_user).action_done()
        order.worker_ids.rate = 95.0
        order.with_user(field_user)._check_piece_rates()
