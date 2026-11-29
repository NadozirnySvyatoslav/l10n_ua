"""Виписка формується при імпорті як native-сутність (Фаза 1 рефактора)."""

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestNativeStatement(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.journal = cls.env['account.journal'].create({
            'name': 'UA Bank NS', 'type': 'bank', 'code': 'NSBK',
            'company_id': cls.company.id})
        partner = cls.env['res.partner'].create({'name': 'P'})
        cls.acc = cls.env['res.partner.bank'].create({
            'acc_number': '26001234567890', 'partner_id': partner.id})
        cls.config = cls.env['l10n_ua.bank.sync.config'].create({
            'name': 'NS', 'provider': 'manual',
            'journal_id': cls.journal.id, 'bank_account_id': cls.acc.id})

    def _job(self, **kw):
        vals = {
            'config_id': self.config.id,
            'date_from': '2018-06-01', 'date_to': '2018-06-30',
            'source_type': 'file', 'source_ref': 'iBank2_2018-06.csv',
        }
        vals.update(kw)
        return self.env['l10n_ua.bank.sync.job'].create(vals)

    def _txs(self):
        return [
            {'id': 't1', 'date': '2018-06-01', 'amount': 100.0,
             'description': 'надходження', 'partner_name': 'A',
             'partner_iban': 'UA111'},
            {'id': 't2', 'date': '2018-06-02', 'amount': -30.0,
             'description': 'списання', 'partner_name': 'B',
             'partner_iban': 'UA222'},
        ]

    def test_exchange_type_manual(self):
        self.assertEqual(self.config.exchange_type, 'manual')

    def test_statement_created_at_import_with_metadata(self):
        job = self._job()
        stmt = job._create_native_statement(self._txs())
        self.assertTrue(stmt)
        self.assertEqual(stmt._name, 'account.bank.statement')
        self.assertEqual(len(stmt.line_ids), 2)
        # Метадані джерела зафіксовані при формуванні.
        self.assertEqual(stmt.l10n_ua_source_type, 'file')
        self.assertEqual(stmt.l10n_ua_source_ref, 'iBank2_2018-06.csv')
        self.assertTrue(stmt.l10n_ua_import_date)
        self.assertEqual(stmt.l10n_ua_sync_job_id, job)

    def test_balance_derived_when_no_source(self):
        job = self._job()
        stmt = job._create_native_statement(self._txs())
        # Без балансів джерела → кінцевий баланс виведено, не звірено.
        self.assertFalse(stmt.l10n_ua_balance_verified)
        self.assertAlmostEqual(stmt.balance_start, 0.0, places=2)
        self.assertAlmostEqual(stmt.balance_end, 70.0, places=2)  # 100 − 30
        self.assertFalse(stmt.l10n_ua_balance_ok)

    def test_balance_verified_from_source(self):
        job = self._job()
        stmt = job._create_native_statement(
            self._txs(), opening=1000.0, closing=1070.0)
        self.assertTrue(stmt.l10n_ua_balance_verified)
        self.assertTrue(stmt.l10n_ua_balance_ok)

    def test_balance_mismatch_flagged(self):
        job = self._job()
        stmt = job._create_native_statement(
            self._txs(), opening=1000.0, closing=9999.0)
        self.assertTrue(stmt.l10n_ua_balance_verified)
        # opening + Σ (1070) != closing (9999) → контроль повноти не пройдено.
        self.assertFalse(stmt.l10n_ua_balance_ok)

    def test_idempotent_reimport(self):
        job1 = self._job()
        stmt1 = job1._create_native_statement(self._txs())
        self.assertEqual(len(stmt1.line_ids), 2)
        # Повторний імпорт тих самих рухів (той самий unique_import_id) — дублів немає.
        job2 = self._job()
        stmt2 = job2._create_native_statement(self._txs())
        self.assertFalse(stmt2)  # усі рухи вже імпортовані

    def test_lines_carry_transaction_data(self):
        job = self._job()
        stmt = job._create_native_statement(self._txs())
        line = stmt.line_ids.sorted('amount')[0]  # −30
        self.assertAlmostEqual(line.amount, -30.0, places=2)
        self.assertEqual(line.payment_ref, 'списання')
        self.assertEqual(line.account_number, 'UA222')
        self.assertEqual(line.l10n_ua_import_uid, 't2')

    def test_partner_matched_on_line(self):
        # Контрагент підбирається за IBAN і ставиться на native-рядок.
        partner = self.env['res.partner'].create({'name': 'ТОВ Контрагент'})
        self.env['res.partner.bank'].create({
            'acc_number': '26007654321098', 'partner_id': partner.id})
        job = self._job()
        stmt = job._create_native_statement([{
            'id': 'p1', 'date': '2018-06-01', 'amount': 500.0,
            'description': 'оплата', 'partner_name': 'ТОВ Контрагент',
            'partner_iban': '26007654321098'}])
        self.assertEqual(stmt.line_ids.partner_id, partner)

    def test_partner_matched_by_sanitized_iban(self):
        # #719: рахунок у картці з пробілами, у виписці — суцільний або з
        # дефісами. Партнер має знайтися (Odoo шукає за sanitized_acc_number).
        partner = self.env['res.partner'].create({'name': 'ТОВ Пробіли'})
        self.env['res.partner.bank'].create({
            'acc_number': '2600 7111 2223 33',
            'partner_id': partner.id})
        job = self._job()
        self.assertEqual(job._match_partner(
            {'partner_iban': '26007111222333'}), partner)
        self.assertEqual(job._match_partner(
            {'partner_iban': ' 2600-7111-2223-33 '}), partner)
        self.assertFalse(job._match_partner(
            {'partner_iban': '26000000000000'}))
        self.assertFalse(job._match_partner({'partner_iban': '  '}))

    def test_partner_match_respects_company(self):
        # #719 п. 2: контрагент іншої компанії з тим самим ЄДРПОУ/IBAN
        # не підхоплюється; спільний (без компанії) — підхоплюється.
        other = self.env['res.company'].create({'name': 'Інша компанія'})
        foreign = self.env['res.partner'].create({
            'name': 'Чужий', 'is_company': True, 'edrpou': '12345678',
            'company_id': other.id})
        self.env['res.partner.bank'].create({
            'acc_number': '26007444555666',
            'partner_id': foreign.id})
        job = self._job()
        self.assertFalse(job._match_partner({'partner_edrpou': '12345678'}))
        self.assertFalse(job._match_partner(
            {'partner_iban': '26007444555666'}))
        shared = self.env['res.partner'].create({
            'name': 'Спільний', 'is_company': True, 'edrpou': '12345678'})
        self.assertEqual(
            job._match_partner({'partner_edrpou': '12345678'}), shared)
        own = self.env['res.partner'].create({
            'name': 'Свій', 'is_company': True, 'edrpou': '12345678',
            'company_id': self.company.id})
        self.assertEqual(
            job._match_partner({'partner_edrpou': '12345678'}), own)

    def test_partner_match_returns_commercial_partner(self):
        # #719 п. 3: за ЄДРПОУ знайшовся дочірній контакт — на рядок іде
        # сама юрособа.
        company_p = self.env['res.partner'].create({
            'name': 'ТОВ Батько', 'is_company': True})
        child = self.env['res.partner'].create({
            'name': 'Бухгалтер', 'parent_id': company_p.id})
        # ЄДРПОУ пишемо лише на дочірній (як буває при ручному введенні).
        child.write({'edrpou': '87654300'})
        company_p.write({'edrpou': False})
        job = self._job()
        self.assertEqual(
            job._match_partner({'partner_edrpou': '87654300'}), company_p)
        bank_child = self.env['res.partner'].create({
            'name': 'Каса', 'parent_id': company_p.id})
        self.env['res.partner.bank'].create({
            'acc_number': '26007888999000',
            'partner_id': bank_child.id})
        self.assertEqual(job._match_partner(
            {'partner_iban': '26007888999000'}), company_p)

    def test_statement_form_view(self):
        """Виписка відкривається власною формою, а не згенерованою."""
        form = self.env.ref('l10n_ua_bank_sync.l10n_ua_bank_statement_view_form')
        views = self.env['account.bank.statement'].get_views([(False, 'form')])
        self.assertEqual(views['views']['form']['id'], form.id)
        action = self.env.ref('l10n_ua_bank_sync.l10n_ua_bank_statement_action')
        self.assertIn(form, action.view_ids.view_id)
        job = self._job()
        stmt = job._create_native_statement(self._txs())
        self.assertEqual(stmt.action_open_sync_job()['res_id'], job.id)
