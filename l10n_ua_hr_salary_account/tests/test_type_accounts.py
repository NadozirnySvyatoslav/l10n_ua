from odoo.tests import TransactionCase, tagged

FIELDS = ('account_debit_id', 'account_credit_id')
MODELS = ('hr.accrual.type', 'hr.deduction.type')


@tagged('post_install', '-at_install')
class TestTypeAccounts(TransactionCase):
    """#743: рахунки видів нарахувань і утримань належать містку."""

    def test_fields_owned_by_bridge(self):
        for model in MODELS:
            for fname in FIELDS:
                field = self.env[model]._fields[fname]
                self.assertEqual(field.comodel_name, 'account.account')
                xmlid = 'field_%s__%s' % (model.replace('.', '_'), fname)
                owners = self.env['ir.model.data'].search([
                    ('model', '=', 'ir.model.fields'), ('name', '=', xmlid),
                ]).mapped('module')
                self.assertEqual(owners, ['l10n_ua_hr_salary_account'],
                                 '%s.%s' % (model, fname))

    def test_values_stored(self):
        account = self.env['account.account'].create({
            'name': 'Test 661', 'code': '661999',
            'account_type': 'liability_current',
        })
        accrual = self.env['hr.accrual.type'].create({
            'name': 'T743', 'code': 'T743', 'account_credit_id': account.id,
        })
        deduction = self.env['hr.deduction.type'].create({
            'name': 'T743', 'code': 'T743', 'account_debit_id': account.id,
        })
        self.assertEqual(accrual.account_credit_id, account)
        self.assertEqual(deduction.account_debit_id, account)

    def test_form_shows_accounts(self):
        group = self.env.ref('account.group_account_user')
        self.env.user.write({'group_ids': [(4, group.id)]})
        for model in MODELS:
            arch = self.env[model].get_view(view_type='form')['arch']
            for fname in FIELDS:
                self.assertIn('name="%s"' % fname, arch, model)
