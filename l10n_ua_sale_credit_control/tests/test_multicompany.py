from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestCreditMultiCompany(TransactionCase):

    def test_customer_group_and_release_isolation(self):
        ua = self.env.company
        other = self.env['res.company'].create({'name': 'Other Co'})
        Group = self.env['l10n_ua.customer.group']
        Release = self.env['l10n_ua.credit.release']
        partner = self.env['res.partner'].create({'name': 'Клієнт'})
        own_group = Group.create({'name': 'Зовнішні', 'company_id': ua.id})
        foreign_group = Group.with_company(other).create({'name': 'External', 'company_id': other.id})
        own_release = Release.create({'partner_id': partner.id, 'reason': 'x', 'company_id': ua.id})
        foreign_release = Release.with_company(other).create(
            {'partner_id': partner.id, 'reason': 'y', 'company_id': other.id})
        user = self.env['res.users'].create({
            'name': 'Other credit controller',
            'login': 'other_credit_controller',
            'company_id': other.id,
            'company_ids': [(6, 0, other.ids)],
            'group_ids': [(6, 0, [self.env.ref('l10n_ua_sale_credit_control.group_credit_manager').id])],
        })
        groups = Group.with_user(user).search([])
        releases = Release.with_user(user).search([])
        self.assertIn(foreign_group, groups)
        self.assertNotIn(own_group, groups)
        self.assertIn(foreign_release, releases)
        self.assertNotIn(own_release, releases)
