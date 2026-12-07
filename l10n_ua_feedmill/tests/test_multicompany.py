from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestFeedmillMultiCompany(TransactionCase):

    def test_cost_plan_isolation(self):
        ua = self.env.company
        other = self.env['res.company'].create({'name': 'Other Co'})
        Plan = self.env['l10n_ua.cost.plan']
        vals = {'name': 'План', 'date_from': '2026-11-01', 'date_to': '2026-11-30'}
        own = Plan.create(dict(vals, company_id=ua.id))
        foreign = Plan.with_company(other).create(dict(vals, company_id=other.id))
        user = self.env['res.users'].create({
            'name': 'Other cost manager',
            'login': 'other_cost_manager',
            'company_id': other.id,
            'company_ids': [(6, 0, other.ids)],
            'group_ids': [(6, 0, [self.env.ref('l10n_ua_feedmill.group_ua_cost_manager').id])],
        })
        visible = Plan.with_user(user).search([])
        self.assertIn(foreign, visible)
        self.assertNotIn(own, visible)
