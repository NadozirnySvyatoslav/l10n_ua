from datetime import date, timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestAgreementLifecycle(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Agreement = cls.env['l10n_ua.agreement']
        cls.partner = cls.env['res.partner'].create({
            'name': 'ТОВ «Покупець»', 'is_company': True, 'company_registry': '12345678'})
        cls.vendor = cls.env['res.partner'].create({'name': 'ТОВ «Постачальник»', 'is_company': True})
        cls.supply = cls.env.ref('l10n_ua_agreement.agreement_type_supply')
        cls.services = cls.env.ref('l10n_ua_agreement.agreement_type_services')
        cls.purchase_type = cls.env.ref('l10n_ua_agreement.agreement_type_purchase')
        # Демо-маршрут (якщо демо завантажено) не має впливати на тести.
        (cls.supply | cls.services | cls.purchase_type).approval_step_ids.unlink()
        cls.salesman = new_test_user(
            cls.env, login='agr_sales', groups='sales_team.group_sale_salesman')
        cls.lawyer = new_test_user(cls.env, login='agr_lawyer', groups='base.group_user')
        cls.accountants = cls.env['res.groups'].create({'name': 'Agreement test accountants'})
        cls.accountant = new_test_user(cls.env, login='agr_accountant', groups='base.group_user')
        cls.accountant.group_ids |= cls.accountants

    def _agreement(self, atype=None, **vals):
        return self.Agreement.create({
            'name': 'Тестовий договір',
            'partner_id': self.partner.id,
            'agreement_type_id': (atype or self.services).id,
            **vals,
        })

    # ------------------------------------------------------------------
    # Шаблони
    # ------------------------------------------------------------------
    def test_type_proposes_template_and_text_is_generated(self):
        agreement = self._agreement(
            self.supply, amount_total=1500, our_signatory='директора Іваненка Івана Івановича',
            our_signature_name='Іван ІВАНЕНКО',
            start_date=date(2026, 3, 5))
        self.assertEqual(agreement.template_id, self.env.ref('l10n_ua_agreement.template_supply'))
        agreement.action_generate_content()
        text = str(agreement.content)
        self.assertIn('ДОГОВІР ПОСТАВКИ', text)
        self.assertIn('ТОВ «Покупець»', text)
        self.assertIn('12345678', text)
        self.assertIn('«Постачальник»', text)
        self.assertIn('в особі директора Іваненка Івана Івановича', text)
        self.assertIn('/ Іван ІВАНЕНКО', text)
        self.assertIn('«05» березня 2026 р.', text)
        self.assertTrue('1&nbsp;500,00' in text or '1\u00a0500,00' in text, text)
        self.assertNotIn('1500.00', text)
        # Сума прописом — українською й лише перше слово з великої.
        words = agreement._amount_in_words()
        self.assertNotIn('Hryvnia', words)
        self.assertNotIn('Dollar', words)
        self.assertEqual(words[:1], words[:1].upper())
        self.assertEqual(words[1:], words[1:].lower())
        # Відмінки ролей і жодних «Покупецьа».
        self.assertIn('Покупцю', text)
        self.assertNotIn('Покупецьа', text)
        self.assertIn('1. ПРЕДМЕТ ДОГОВОРУ', text)

    def test_section_items_follow_section_number(self):
        """У шаблоні послуг немає розділу «Якість»: відповідальність — розділ 4."""
        agreement = self._agreement(self.services)
        agreement.action_generate_content()
        text = str(agreement.content)
        self.assertIn('4. ВІДПОВІДАЛЬНІСТЬ СТОРІН', text)
        self.assertIn('4.1. За невиконання', text)
        self.assertNotIn('5.1. За невиконання', text)

    def test_purchase_template_swaps_parties(self):
        agreement = self._agreement(self.purchase_type, partner_id=self.vendor.id)
        self.assertEqual(agreement.direction, 'purchase')
        agreement.action_generate_content()
        text = str(agreement.content)
        # Постачальник — контрагент, покупець — наша компанія.
        self.assertLess(text.index('ТОВ «Постачальник»'), text.index(self.env.company.name))

    def test_amendment_template(self):
        main = self._agreement(self.services, code='77', start_date=date(2026, 1, 15))
        main.action_to_sign()
        main.action_mark_signed()
        amendment = self.Agreement.create({
            'name': 'Зміна ціни', 'partner_id': self.partner.id, 'parent_id': main.id,
            'amount_total': 3000, 'subject': '<p>Пункт 2.1 викласти в новій редакції.</p>'})
        self.assertTrue(amendment.template_id.for_amendment)
        amendment.action_generate_content()
        text = str(amendment.content)
        self.assertIn('ДОДАТКОВА УГОДА', text)
        self.assertIn('до Договору № 77 від «15» січня 2026 р.', text)
        self.assertIn('Пункт 2.1 викласти', text)

    def test_unsafe_template_is_refused(self):
        with self.assertRaises(ValidationError):
            self.env['l10n_ua.agreement.clause'].create({
                'name': 'Злам', 'body': '<t t-out="agreement.env"/>'})
        with self.assertRaises(ValidationError):
            self.env['l10n_ua.agreement.template'].create({
                'name': 'Злам', 'header': '<t t-out="agreement.sudo().write(1)"/>'})

    def test_only_admin_edits_template_text(self):
        template = self.env.ref('l10n_ua_agreement.template_services')
        with self.assertRaises(AccessError):
            template.with_user(self.salesman).write({'header': '<p>Інший</p>'})

    # ------------------------------------------------------------------
    # Журнал реєстрації
    # ------------------------------------------------------------------
    def test_type_registration_journal(self):
        self.supply.action_create_sequence()
        self.supply.sequence_prefix = 'П/'
        first = self._agreement(self.supply)
        second = self._agreement(self.supply)
        self.assertTrue(first.code.startswith('П/'))
        self.assertNotEqual(first.code, second.code)
        other = self._agreement(self.services)
        self.assertFalse(other.code.startswith('П/'))

    # ------------------------------------------------------------------
    # Погодження
    # ------------------------------------------------------------------
    def _route(self):
        self.supply.approval_step_ids = [
            (0, 0, {'sequence': 10, 'name': 'Юрист', 'user_id': self.lawyer.id}),
            (0, 0, {'sequence': 20, 'name': 'Бухгалтерія', 'group_id': self.accountants.id}),
            (0, 0, {'sequence': 30, 'name': 'Директор', 'user_id': self.lawyer.id,
                    'min_amount': 1_000_000}),
        ]

    def test_without_route_goes_to_signing(self):
        agreement = self._agreement(self.services)
        agreement.action_to_sign()
        self.assertEqual(agreement.state, 'to_sign')
        self.assertFalse(agreement.approval_ids)

    def test_approval_route(self):
        self._route()
        agreement = self._agreement(self.supply, amount_total=5000, user_id=self.salesman.id)
        agreement.action_to_sign()
        self.assertEqual(agreement.state, 'approval')
        # Крок із порогом 1 000 000 не застосовано.
        self.assertEqual(agreement.approval_ids.mapped('name'), ['Юрист', 'Бухгалтерія'])
        self.assertEqual(agreement.approval_ids.mapped('state'), ['pending', 'waiting'])
        self.assertTrue(agreement.with_user(self.lawyer).can_approve)
        self.assertFalse(agreement.with_user(self.accountant).can_approve)
        self.assertIn(agreement, self.Agreement.with_user(self.lawyer).search(
            [('is_my_approval', '=', True)]))
        with self.assertRaises(UserError):
            agreement.with_user(self.accountant).action_approve()

        agreement.with_user(self.lawyer).action_approve('ок')
        self.assertEqual(agreement.approval_ids.mapped('state'), ['approved', 'pending'])
        self.assertEqual(agreement.approval_ids[0].done_by_id, self.lawyer)
        self.assertTrue(agreement.activity_ids.filtered(
            lambda a: a.user_id == self.accountant))

        agreement.with_user(self.accountant).action_approve()
        self.assertEqual(agreement.state, 'to_sign')
        self.assertFalse(agreement.activity_ids.filtered(
            lambda a: a.activity_type_id == self.env.ref(
                'l10n_ua_agreement.mail_activity_agreement_approval')))

    def test_rejection_returns_to_draft(self):
        self._route()
        agreement = self._agreement(self.supply, amount_total=5000, user_id=self.salesman.id)
        agreement.action_to_sign()
        wizard = self.env['l10n_ua.agreement.approval.wizard'].with_user(self.lawyer).create({
            'agreement_id': agreement.id, 'decision': 'reject'})
        with self.assertRaises(UserError):
            wizard.action_confirm()
        wizard.comment = 'Немає пункту про гарантію'
        wizard.action_confirm()
        self.assertEqual(agreement.state, 'draft')
        self.assertEqual(agreement.approval_ids[0].state, 'rejected')
        self.assertTrue(agreement.activity_ids.filtered(lambda a: a.user_id == self.salesman))
        # Повторна відправка будує маршрут заново.
        agreement.action_to_sign()
        self.assertEqual(agreement.approval_ids.mapped('state'), ['pending', 'waiting'])

    def test_kep_requires_approval_first(self):
        self._route()
        agreement = self._agreement(self.supply, amount_total=5000)
        with self.assertRaises(UserError):
            agreement.action_sign_kep()

    # ------------------------------------------------------------------
    # Зобов'язання, строки, пролонгація, розірвання
    # ------------------------------------------------------------------
    def _signed(self, **vals):
        agreement = self._agreement(self.services, **vals)
        agreement.action_to_sign()
        agreement.action_mark_signed()
        return agreement

    def test_obligations_overdue_and_reminder(self):
        today = fields.Date.today()
        agreement = self._signed(user_id=self.salesman.id)
        Obligation = self.env['l10n_ua.agreement.obligation']
        late = Obligation.create({'agreement_id': agreement.id, 'name': 'Аванс',
                                  'date_due': today - timedelta(days=3), 'amount': 100})
        soon = Obligation.create({'agreement_id': agreement.id, 'name': 'Поставка',
                                  'date_due': today + timedelta(days=5), 'user_id': self.salesman.id})
        far = Obligation.create({'agreement_id': agreement.id, 'name': 'Звіт',
                                 'date_due': today + timedelta(days=60)})
        self.assertTrue(late.is_overdue)
        self.assertFalse(soon.is_overdue)
        self.assertEqual(agreement.obligation_overdue_count, 1)
        self.assertEqual(Obligation.search([('is_overdue', '=', True),
                                            ('agreement_id', '=', agreement.id)]), late)
        self.assertIn(agreement, self.Agreement.search([('obligation_ids.is_overdue', '=', True)]))

        Obligation._cron_remind()
        self.assertTrue(soon.activity_ids and late.activity_ids)
        self.assertFalse(far.activity_ids)
        self.assertEqual(soon.activity_ids.user_id, self.salesman)

        late.action_done()
        self.assertEqual(late.state, 'done')
        self.assertFalse(late.is_overdue)
        self.assertFalse(late.activity_ids)

    def test_address_without_name_and_single_period(self):
        self.partner.write({'city': 'Київ', 'street': 'вул. Хрещатик, 1', 'zip': '01001'})
        agreement = self._agreement(self.services, end_date=date(2027, 12, 31))
        agreement.action_generate_content()
        text = str(agreement.content)
        self.assertIn('Адреса: 01001, Київ, вул. Хрещатик, 1', text)
        self.assertIn('«31» грудня 2027 р.</p>', text)
        self.assertNotIn('р..', text)

    def test_reminder_in_recipient_language(self):
        if 'uk_UA' not in dict(self.env['res.lang'].get_installed()):
            self.skipTest('uk_UA is not installed')
        self.salesman.lang = 'uk_UA'
        agreement = self._signed(user_id=self.salesman.id)
        obligation = self.env['l10n_ua.agreement.obligation'].create({
            'agreement_id': agreement.id, 'name': 'Аванс', 'user_id': self.salesman.id,
            'date_due': fields.Date.today() + timedelta(days=2)})
        self.env['l10n_ua.agreement.obligation'].with_context(lang='en_US')._cron_remind()
        self.assertEqual(obligation.activity_ids.summary, "Строк зобов'язання: Аванс")

    def test_auto_renewal_and_expiry(self):
        yesterday = fields.Date.today() - timedelta(days=1)
        renewing = self._signed(end_date=yesterday, auto_renew=True, renewal_months=12)
        ending = self._signed(end_date=yesterday, auto_renew=False)
        self.Agreement._cron_expire()
        self.assertEqual(renewing.state, 'signed')
        self.assertEqual(renewing.end_date, yesterday + timedelta(days=0) + _months(12))
        self.assertEqual(renewing.renewal_count, 1)
        self.assertEqual(ending.state, 'expired')
        # Завершений договір можна продовжити вручну.
        ending.action_renew()
        self.assertEqual(ending.state, 'signed')

    def test_type_defaults(self):
        self.services.write({'auto_renew': True, 'renewal_months': 6, 'notice_days': 45,
                             'duration_months': 12})
        with Form(self.Agreement) as form:
            form.name = 'Строковий'
            form.partner_id = self.partner
            form.start_date = date(2026, 2, 1)
            form.agreement_type_id = self.services
            self.assertTrue(form.auto_renew)
            self.assertEqual(form.renewal_months, 6)
            self.assertEqual(form.notice_days, 45)
            self.assertEqual(form.end_date, date(2027, 1, 31))

    def test_expiry_reminder(self):
        today = fields.Date.today()
        agreement = self._signed(end_date=today + timedelta(days=10), notice_days=30,
                                 user_id=self.salesman.id)
        later = self._signed(end_date=today + timedelta(days=90), notice_days=30)
        self.Agreement._cron_remind_expiry()
        expiry = self.env.ref('l10n_ua_agreement.mail_activity_agreement_expiry')
        self.assertEqual(agreement.activity_ids.activity_type_id, expiry)
        self.assertFalse(later.activity_ids.filtered(lambda a: a.activity_type_id == expiry))
        # Повторно не нагадує.
        self.Agreement._cron_remind_expiry()
        self.assertEqual(len(agreement.activity_ids), 1)

    def test_termination(self):
        today = fields.Date.today()
        agreement = self._signed()
        Obligation = self.env['l10n_ua.agreement.obligation']
        past = Obligation.create({'agreement_id': agreement.id, 'name': 'Аванс',
                                  'date_due': today - timedelta(days=1)})
        future = Obligation.create({'agreement_id': agreement.id, 'name': 'Етап 2',
                                    'date_due': today + timedelta(days=30)})
        reason = self.env.ref('l10n_ua_agreement.termination_reason_mutual')
        self.env['l10n_ua.agreement.terminate.wizard'].create({
            'agreement_id': agreement.id, 'reason_id': reason.id, 'date': today,
        }).action_confirm()
        self.assertEqual(agreement.state, 'terminated')
        self.assertEqual(agreement.termination_reason_id, reason)
        self.assertEqual(future.state, 'cancelled')
        self.assertEqual(past.state, 'open')
        with self.assertRaises(UserError):
            agreement._terminate(today, reason)

    def test_print_uses_generated_text(self):
        agreement = self._agreement(self.services)
        agreement.action_generate_content()
        html = self.env['ir.actions.report']._render_qweb_html(
            'l10n_ua_agreement.action_report_agreement', agreement.ids)[0].decode()
        self.assertIn('o_agreement_text', html)
        self.assertIn('ДОГОВІР ПРО НАДАННЯ ПОСЛУГ', html)


def _months(n):
    from dateutil.relativedelta import relativedelta
    return relativedelta(months=n)
