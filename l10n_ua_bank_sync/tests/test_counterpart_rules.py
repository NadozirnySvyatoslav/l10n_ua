"""Правила кор. рахунку: модель звірки підставляє рахунок у рядок виписки."""

from odoo.tests import TransactionCase, tagged

from odoo.addons.l10n_ua_bank_sync.hooks import create_default_counterpart_rules


@tagged('post_install', '-at_install')
class TestCounterpartRules(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.journal = cls.env['account.journal'].create({
            'name': 'UA Bank CR', 'type': 'bank', 'code': 'CRBK'})
        cls.journal_other = cls.env['account.journal'].create({
            'name': 'UA Bank CR2', 'type': 'bank', 'code': 'CRB2'})
        Account = cls.env['account.account']
        cls.acc_fee = Account.create({
            'code': '929801', 'name': 'Комісія банку (тест)', 'account_type': 'expense'})
        cls.acc_loan = Account.create({
            'code': '685801', 'name': 'Фінансова допомога (тест)',
            'account_type': 'liability_current', 'reconcile': True})
        Rule = cls.env['account.reconcile.model']
        cls.rule_fee = Rule.create({
            'name': 'Комісія (тест)', 'sequence': 1, 'rule_type': 'reco_model',
            'l10n_ua_match_direction': 'out',
            'match_label': 'contains', 'match_label_param': 'КОМІСІЯ',
            'line_ids': [(0, 0, {'account_id': cls.acc_fee.id})]})
        cls.rule_loan = Rule.create({
            'name': 'Фіндопомога (тест)', 'sequence': 2, 'rule_type': 'reco_model',
            'l10n_ua_match_direction': 'in',
            'match_journal_ids': [(6, 0, cls.journal.ids)],
            'match_label': 'match_regex', 'match_label_param': r'фін\w*\s+допомог',
            'match_amount': 'greater', 'match_amount_min': 1000,
            'line_ids': [(0, 0, {'account_id': cls.acc_loan.id})]})
        cls.StLine = cls.env['account.bank.statement.line']

    def _line(self, ref, amount, journal=None, **vals):
        return self.StLine.create({
            'journal_id': (journal or self.journal).id, 'date': '2026-12-01',
            'payment_ref': ref, 'amount': amount, **vals})

    def test_fee_rule_on_create(self):
        st_line = self._line('Комісія банку за РКО за листопад', -120.0)
        self.assertEqual(st_line.l10n_ua_counterpart_account_id, self.acc_fee)
        self.assertEqual(st_line.l10n_ua_reconcile_model_id, self.rule_fee)
        self.assertTrue(st_line.is_reconciled)
        self.assertIn(self.acc_fee, st_line.move_id.line_ids.account_id)

    def test_direction_journal_amount_regex(self):
        # надходження не підпадає під правило комісії (лише списання)
        self.assertFalse(self._line('Повернення комісії', 50.0).l10n_ua_counterpart_account_id)
        self.assertEqual(self._line('Поворотна фінансова допомога від засновника', 150000.0)
                         .l10n_ua_counterpart_account_id, self.acc_loan)
        # інший журнал, мала сума, списання — правило не спрацьовує
        self.assertFalse(self._line('Фінансова допомога', 150000.0, self.journal_other)
                         .l10n_ua_counterpart_account_id)
        self.assertFalse(self._line('Фінансова допомога', 500.0).l10n_ua_counterpart_account_id)
        self.assertFalse(self._line('Фінансова допомога', -150000.0).l10n_ua_counterpart_account_id)

    def test_manual_choice_wins(self):
        other = self.env['account.account'].create({
            'code': '949801', 'name': 'Інші витрати (тест)', 'account_type': 'expense'})
        st_line = self._line('Комісія', -10.0, l10n_ua_counterpart_account_id=other.id)
        self.assertEqual(st_line.l10n_ua_counterpart_account_id, other)
        self.assertFalse(st_line.l10n_ua_reconcile_model_id)

    def test_apply_to_existing_lines(self):
        st_line = self._line('Плата за обслуговування рахунку', -30.0)
        self.assertFalse(st_line.l10n_ua_counterpart_account_id)
        self.rule_fee.match_label_param = 'обслуговування'
        st_line.action_l10n_ua_apply_counterpart_rules()
        self.assertEqual(st_line.l10n_ua_counterpart_account_id, self.acc_fee)
        self.assertTrue(st_line.is_reconciled)

    def test_skip_context(self):
        st_line = self.StLine.with_context(l10n_ua_skip_counterpart_rules=True).create({
            'journal_id': self.journal.id, 'date': '2026-12-01',
            'payment_ref': 'Комісія', 'amount': -5.0})
        self.assertFalse(st_line.l10n_ua_counterpart_account_id)

    def test_default_rule_created_once(self):
        self.company.account_fiscal_country_id = self.env.ref('base.ua')
        Rule = self.env['account.reconcile.model']
        create_default_counterpart_rules(self.env)
        create_default_counterpart_rules(self.env)
        rules = Rule.search([('company_id', '=', self.company.id), ('name', '=', 'Комісія банку')])
        self.assertEqual(len(rules), 1)
        self.assertTrue(rules.line_ids.account_id.code.startswith('92'))
