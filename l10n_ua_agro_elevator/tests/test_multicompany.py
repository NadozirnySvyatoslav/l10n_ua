from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestElevatorMultiCompany(TransactionCase):

    def test_tariff_isolation(self):
        ua = self.env.company
        other = self.env['res.company'].create({'name': 'Other Co'})
        Tariff = self.env['l10n_ua.elevator.tariff']
        own = Tariff.create({'operation': 'cleaning', 'rate': 90, 'company_id': ua.id})
        foreign = Tariff.with_company(other).create({'operation': 'cleaning', 'rate': 80, 'company_id': other.id})
        user = self.env['res.users'].create({
            'name': 'Other elevator user',
            'login': 'other_elevator_user',
            'company_id': other.id,
            'company_ids': [(6, 0, other.ids)],
            'group_ids': [(6, 0, [self.env.ref('l10n_ua_agro_elevator.group_ua_elevator_manager').id])],
        })
        visible = Tariff.with_user(user).search([])
        self.assertIn(foreign, visible)
        self.assertNotIn(own, visible)
