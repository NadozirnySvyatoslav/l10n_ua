import base64
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date

from .agreement_type import DIRECTIONS


def _lang_env(record, user):
    """Середовище з мовою адресата: підписи активностей, які ставить cron або
    інший користувач, мають бути мовою того, хто їх отримає."""
    return record.with_context(lang=user.lang or record.env.lang).env


class L10nUaAgreement(models.Model):
    _name = 'l10n_ua.agreement'
    _description = 'Agreement'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'l10n_ua.sign.mixin']
    _order = 'start_date desc, id desc'
    _rec_names_search = ['code', 'name']

    _code_uniq = models.Constraint(
        'UNIQUE(code, commercial_partner_id, company_id)',
        'This agreement number already exists for this partner.',
    )

    code = fields.Char(
        string='Number', required=True, copy=False, tracking=True, index='trigram',
        default='/',
        help='Taken from the agreement sequence when left as "/".',
    )
    name = fields.Char(string='Title', required=True, tracking=True)
    direction = fields.Selection(
        DIRECTIONS, required=True, tracking=True,
        compute='_compute_direction', store=True, readonly=False, precompute=True,
    )
    agreement_type_id = fields.Many2one(
        'l10n_ua.agreement.type', string='Type', tracking=True,
        domain="[('direction', '=', direction)]",
    )
    partner_id = fields.Many2one(
        'res.partner', string='Partner', required=True, tracking=True,
        ondelete='restrict', index=True,
    )
    commercial_partner_id = fields.Many2one(
        'res.partner', compute='_compute_commercial_partner_id',
        store=True, precompute=True, index=True,
    )
    company_id = fields.Many2one(
        'res.company', required=True, index=True,
        default=lambda self: self.env.company,
    )
    user_id = fields.Many2one(
        'res.users', string='Responsible', tracking=True,
        default=lambda self: self.env.user,
    )
    state = fields.Selection(
        [
            ('draft', 'Draft'),
            ('approval', 'Approval'),
            ('to_sign', 'To Sign'),
            ('signed', 'Signed'),
            ('expired', 'Expired'),
            ('terminated', 'Terminated'),
            ('cancelled', 'Cancelled'),
        ],
        string='Status', required=True, default='draft', tracking=True, copy=False,
    )
    active = fields.Boolean(default=True)
    start_date = fields.Date(
        string='Start Date', tracking=True, default=fields.Date.context_today)
    end_date = fields.Date(
        string='End Date', tracking=True,
        help='Leave empty for an agreement valid until the obligations are fulfilled.',
    )
    signature_date = fields.Date(string='Signature Date', tracking=True, copy=False)
    parent_id = fields.Many2one(
        'l10n_ua.agreement', string='Main Agreement', index=True,
        ondelete='cascade', copy=False,
        help='Set on amendments: the agreement they amend.',
    )
    amendment_ids = fields.One2many('l10n_ua.agreement', 'parent_id', string='Amendments')
    amendment_count = fields.Integer(compute='_compute_amendment_count')
    is_amendment = fields.Boolean(
        compute='_compute_is_amendment', store=True, precompute=True)
    subject = fields.Html(
        compute='_compute_subject', store=True, readonly=False, precompute=True)
    currency_id = fields.Many2one(
        'res.currency', required=True,
        default=lambda self: self.env.company.currency_id,
    )
    amount_total = fields.Monetary(string='Amount', tracking=True)
    note = fields.Html(string='Internal Note')

    # КЕП: підпис нашої сторони (CAdES із вбудованим PDF) і підписаний
    # контрагентом документ (скан або його .p7s).
    kep_signature = fields.Binary(string='Our КЕП Signature', attachment=True, copy=False)
    kep_signature_filename = fields.Char(copy=False)
    kep_signed_by_id = fields.Many2one('res.users', string='Signed by', copy=False, readonly=True)
    kep_signed_on = fields.Datetime(string='Signed on', copy=False, readonly=True)
    signed_document = fields.Binary(
        string='Signed Document', attachment=True, copy=False,
        help='The agreement signed by both parties: a scan or a signed file.',
    )
    signed_filename = fields.Char(copy=False)

    # --- Реєстрація, шаблон і текст ---
    registration_date = fields.Date(
        string='Registration Date', default=fields.Date.context_today, copy=False,
        help='Date of entry in the agreement registration journal.')
    tag_ids = fields.Many2many('l10n_ua.agreement.tag', string='Tags')
    template_id = fields.Many2one(
        'l10n_ua.agreement.template', string='Template',
        compute='_compute_template_id', store=True, readonly=False, precompute=True,
        domain="[('direction', '=', direction), ('for_amendment', '=', is_amendment),"
               " '|', ('agreement_type_ids', '=', False),"
               " ('agreement_type_ids', 'in', agreement_type_id)]",
    )
    content = fields.Html(
        string='Agreement Text', sanitize_style=True, copy=False,
        help='Generated from the template; edit it before sending for approval. '
             'When filled, it is printed instead of the standard layout.')
    place = fields.Char(
        string='Place of Signing',
        compute='_compute_place', store=True, readonly=False, precompute=True)

    # --- Підписанти ---
    our_signatory = fields.Char(
        string='Our Signatory',
        help='Position and full name in the genitive case, as in the preamble '
             '"in the person of": директора Петренка Петра Петровича.')
    our_signatory_basis = fields.Char(
        string='Acting under (ours)', default='Статуту',
        help='The document the signatory acts under, in the genitive case: '
             'Статуту, довіреності № … від …')
    our_signature_name = fields.Char(
        string='Our Name under Signature',
        help='Printed under the signature: Петро ПЕТРЕНКО.')
    partner_signatory = fields.Char(
        string="Partner's Signatory",
        help='Position and full name in the genitive case: директора Коваль Олени Іванівни.')
    partner_signatory_basis = fields.Char(string='Acting under (partner)', default='Статуту')
    partner_signature_name = fields.Char(
        string="Partner's Name under Signature",
        help='Printed under the signature: Олена КОВАЛЬ.')

    # --- Умови ---
    payment_term_id = fields.Many2one('account.payment.term', string='Payment Terms')
    auto_renew = fields.Boolean(
        string='Auto-renewal', tracking=True,
        compute='_compute_type_defaults', store=True, readonly=False, precompute=True,
        help='On the end date the agreement is extended by the renewal term '
             'unless it was terminated.')
    renewal_months = fields.Integer(
        string='Renewal Term (months)',
        compute='_compute_type_defaults', store=True, readonly=False, precompute=True)
    notice_days = fields.Integer(
        string='Notice Period (days)',
        compute='_compute_type_defaults', store=True, readonly=False, precompute=True,
        help='The responsible person is reminded this many days before the end date.')
    renewal_count = fields.Integer(string='Renewals', readonly=True, copy=False)
    expiry_reminder_sent = fields.Boolean(copy=False)
    days_to_end = fields.Integer(string='Days Left', compute='_compute_days_to_end')

    # --- Погодження ---
    approval_ids = fields.One2many(
        'l10n_ua.agreement.approval', 'agreement_id', string='Approvals', copy=False)
    can_approve = fields.Boolean(compute='_compute_can_approve')
    is_my_approval = fields.Boolean(
        string='To Approve by Me', compute='_compute_can_approve',
        search='_search_is_my_approval')

    # --- Виконання ---
    obligation_ids = fields.One2many(
        'l10n_ua.agreement.obligation', 'agreement_id', string='Obligations', copy=True)
    obligation_count = fields.Integer(compute='_compute_obligation_stats')
    obligation_overdue_count = fields.Integer(
        string='Overdue Obligations', compute='_compute_obligation_stats')

    # --- Припинення ---
    termination_date = fields.Date(string='Termination Date', tracking=True, copy=False)
    termination_reason_id = fields.Many2one(
        'l10n_ua.agreement.termination.reason', string='Termination Reason',
        tracking=True, copy=False)
    termination_note = fields.Text(string='Termination Details', copy=False)

    sale_order_ids = fields.One2many('sale.order', 'l10n_ua_agreement_id', string='Sales Orders')
    sale_order_count = fields.Integer(compute='_compute_sale_order_count')

    @api.depends('agreement_type_id')
    def _compute_direction(self):
        for rec in self:
            if rec.agreement_type_id:
                rec.direction = rec.agreement_type_id.direction
            elif not rec.direction:
                rec.direction = rec.parent_id.direction or 'sale'

    @api.depends('agreement_type_id', 'is_amendment', 'direction')
    def _compute_template_id(self):
        Template = self.env['l10n_ua.agreement.template']
        for rec in self:
            if rec.content:
                continue
            template = Template
            if not rec.is_amendment and rec.agreement_type_id.template_id:
                template = rec.agreement_type_id.template_id
            elif rec.is_amendment:
                template = Template.search([
                    ('for_amendment', '=', True),
                    ('direction', '=', rec.direction or 'sale'),
                ], limit=1)
            if template or (rec.template_id and rec.template_id.direction != rec.direction):
                rec.template_id = template

    @api.depends('company_id')
    def _compute_place(self):
        for rec in self:
            if not rec.place:
                rec.place = rec.company_id.city

    @api.depends('agreement_type_id')
    def _compute_type_defaults(self):
        for rec in self:
            atype = rec.agreement_type_id
            if not atype:
                if not rec.renewal_months:
                    rec.renewal_months = 12
                if not rec.notice_days:
                    rec.notice_days = 30
                continue
            rec.auto_renew = atype.auto_renew
            rec.renewal_months = atype.renewal_months or 12
            rec.notice_days = atype.notice_days

    @api.onchange('agreement_type_id', 'start_date')
    def _onchange_duration(self):
        months = self.agreement_type_id.duration_months
        if months and self.start_date and not self._origin.end_date:
            self.end_date = self.start_date + relativedelta(months=months, days=-1)

    def _compute_days_to_end(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.days_to_end = (rec.end_date - today).days if rec.end_date else 0

    @api.depends_context('uid')
    @api.depends('approval_ids.state', 'state')
    def _compute_can_approve(self):
        for rec in self:
            rec.can_approve = rec.state == 'approval' and any(
                line.state == 'pending' and line._user_can_decide(self.env.user)
                for line in rec.approval_ids)
            rec.is_my_approval = rec.can_approve

    def _search_is_my_approval(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            return NotImplemented
        lines = self.env['l10n_ua.agreement.approval'].sudo().search([
            ('state', '=', 'pending'),
            '|', ('user_id', '=', self.env.uid),
            '&', ('user_id', '=', False), ('group_id', 'in', self.env.user.all_group_ids.ids),
        ])
        ids = lines.agreement_id.filtered(lambda a: a.state == 'approval').ids
        positive = (operator == '=') == value
        return [('id', 'in' if positive else 'not in', ids)]

    @api.depends('obligation_ids.state', 'obligation_ids.date_due')
    def _compute_obligation_stats(self):
        for rec in self:
            rec.obligation_count = len(rec.obligation_ids)
            rec.obligation_overdue_count = len(rec.obligation_ids.filtered('is_overdue'))

    @api.depends('partner_id')
    def _compute_commercial_partner_id(self):
        for rec in self:
            rec.commercial_partner_id = rec.partner_id.commercial_partner_id

    @api.depends('agreement_type_id')
    def _compute_subject(self):
        for rec in self:
            if rec.agreement_type_id.subject_template and not rec.subject:
                rec.subject = rec.agreement_type_id.subject_template

    @api.depends('parent_id')
    def _compute_is_amendment(self):
        for rec in self:
            rec.is_amendment = bool(rec.parent_id)

    @api.depends('amendment_ids')
    def _compute_amendment_count(self):
        for rec in self:
            rec.amendment_count = len(rec.amendment_ids)

    @api.depends('sale_order_ids')
    def _compute_sale_order_count(self):
        for rec in self:
            rec.sale_order_count = len(rec.sale_order_ids)

    @api.depends('code', 'name', 'start_date')
    def _compute_display_name(self):
        for rec in self:
            label = _('No. %s', rec.code) if rec.code else ''
            if rec.start_date:
                label = _('%(number)s of %(date)s', number=label,
                          date=format_date(self.env, rec.start_date))
            rec.display_name = f'{label} {rec.name or ""}'.strip()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code', '/') in ('/', False, ''):
                company = self.env['res.company'].browse(
                    vals.get('company_id')) or self.env.company
                atype = self.env['l10n_ua.agreement.type'].browse(vals.get('agreement_type_id'))
                if atype.sequence_id:
                    vals['code'] = atype.sequence_id.with_company(company).next_by_id(
                        sequence_date=vals.get('start_date')) or '/'
                else:
                    vals['code'] = self.env['ir.sequence'].with_company(company).next_by_code(
                        'l10n_ua.agreement', sequence_date=vals.get('start_date')) or '/'
        return super().create(vals_list)

    def copy_data(self, default=None):
        vals_list = super().copy_data(default)
        for rec, vals in zip(self, vals_list):
            vals.setdefault('name', _('%s (copy)', rec.name))
        return vals_list

    # ------------------------------------------------------------------
    # Стани
    # ------------------------------------------------------------------
    def action_to_sign(self):
        """Відправити на погодження за маршрутом типу; без маршруту — на підпис."""
        for rec in self:
            if rec.state != 'draft':
                continue
            steps = rec.agreement_type_id.approval_step_ids.filtered(
                lambda s: not s.min_amount or rec.amount_total >= s.min_amount)
            rec.approval_ids.unlink()
            if not steps:
                rec.state = 'to_sign'
                continue
            rec.write({
                'state': 'approval',
                'approval_ids': [(0, 0, {
                    'sequence': step.sequence,
                    'name': step.name,
                    'user_id': step.user_id.id,
                    'group_id': step.group_id.id,
                }) for step in steps],
            })
            rec.message_post(body=_('Sent for approval.'))
            rec._approval_advance()

    def _approval_advance(self):
        """Відкрити наступні кроки маршруту або, якщо все погоджено, — на підпис."""
        activity = 'l10n_ua_agreement.mail_activity_agreement_approval'
        for rec in self:
            lines = rec.approval_ids.sudo()
            if lines.filtered(lambda l: l.state == 'pending'):
                continue
            waiting = lines.filtered(lambda l: l.state == 'waiting')
            if not waiting:
                rec.sudo().write({'state': 'to_sign'})
                rec.activity_unlink([activity])
                rec.message_post(body=_('Approved by all steps of the route; ready to sign.'))
                continue
            first = min(waiting.mapped('sequence'))
            current = waiting.filtered(lambda l: l.sequence == first)
            current.write({'state': 'pending'})
            for line in current:
                for user in line._approvers():
                    rec.sudo().activity_schedule(
                        activity, user_id=user.id,
                        summary=_lang_env(rec, user)._('Approve: %s', line.name))

    def _my_pending_approvals(self):
        self.ensure_one()
        if self.state != 'approval':
            raise UserError(_('The agreement is not awaiting approval.'))
        lines = self.approval_ids.sudo().filtered(
            lambda l: l.state == 'pending' and l._user_can_decide(self.env.user))
        if not lines:
            raise UserError(_('You have no approval step to decide on this agreement.'))
        return lines

    def action_approve(self, comment=False):
        activity = 'l10n_ua_agreement.mail_activity_agreement_approval'
        for rec in self:
            lines = rec._my_pending_approvals()
            lines.write({
                'state': 'approved',
                'done_by_id': self.env.user.id,
                'done_on': fields.Datetime.now(),
                'comment': comment or False,
            })
            rec.sudo().activity_feedback(
                [activity], user_id=self.env.user.id, feedback=comment or None)
            rec.sudo().message_post(body=_('Approved: %s', ', '.join(lines.mapped('name'))))
            rec._approval_advance()

    def action_reject(self, comment):
        activity = 'l10n_ua_agreement.mail_activity_agreement_approval'
        for rec in self:
            lines = rec._my_pending_approvals()
            lines.write({
                'state': 'rejected',
                'done_by_id': self.env.user.id,
                'done_on': fields.Datetime.now(),
                'comment': comment,
            })
            rec.sudo().write({'state': 'draft'})
            rec.sudo().activity_unlink([activity])
            rec.sudo().message_post(body=_('Rejected (%(step)s): %(comment)s',
                                           step=', '.join(lines.mapped('name')),
                                           comment=comment))
            if rec.user_id:
                rec.sudo().activity_schedule(
                    'mail.mail_activity_data_todo', user_id=rec.user_id.id,
                    summary=_lang_env(rec, rec.user_id)._('Agreement rejected at approval'),
                    note=comment)

    def action_open_decision_wizard(self):
        self.ensure_one()
        self._my_pending_approvals()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Approval Decision'),
            'res_model': 'l10n_ua.agreement.approval.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_agreement_id': self.id,
                'default_decision': self.env.context.get('decision', 'approve'),
            },
        }

    def action_mark_signed(self):
        for rec in self:
            rec.write({
                'state': 'signed',
                'signature_date': rec.signature_date or fields.Date.context_today(rec),
            })

    def action_draft(self):
        for rec in self:
            rec.approval_ids.sudo().unlink()
        self.write({'state': 'draft'})

    def action_cancel(self):
        self.write({'state': 'cancelled'})
        self.activity_unlink(['l10n_ua_agreement.mail_activity_agreement_approval'])

    def action_open_terminate_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Terminate Agreement'),
            'res_model': 'l10n_ua.agreement.terminate.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_agreement_id': self.id},
        }

    def _terminate(self, date, reason, note=False):
        for rec in self:
            if rec.state != 'signed':
                raise UserError(_('Only a signed agreement can be terminated.'))
            rec.write({
                'state': 'terminated',
                'termination_date': date,
                'termination_reason_id': reason.id,
                'termination_note': note,
            })
            rec.obligation_ids.filtered(
                lambda o: o.state == 'open' and o.date_due > date).action_cancel()

    def action_renew(self):
        """Продовжити строк дії на строк пролонгації."""
        for rec in self:
            if rec.state not in ('signed', 'expired') or not rec.end_date:
                raise UserError(_('Only a signed agreement with an end date can be renewed.'))
            rec._renew()

    def _renew(self):
        for rec in self:
            months = rec.renewal_months or 12
            old_end = rec.end_date
            rec.write({
                'end_date': old_end + relativedelta(months=months),
                'state': 'signed',
                'renewal_count': rec.renewal_count + 1,
                'expiry_reminder_sent': False,
            })
            rec.message_post(body=_(
                'Renewed for %(months)s months: valid until %(date)s.',
                months=months, date=format_date(self.env, rec.end_date)))

    @api.model
    def _cron_expire(self):
        """Строк дії минув: автопролонгація або «Завершений»."""
        ended = self.search([
            ('state', '=', 'signed'),
            ('end_date', '!=', False),
            ('end_date', '<', fields.Date.context_today(self)),
        ])
        for rec in ended:
            if rec.auto_renew:
                rec._renew()
            else:
                rec.state = 'expired'

    @api.model
    def _cron_remind_expiry(self):
        """Нагадати відповідальному про закінчення строку дії."""
        today = fields.Date.context_today(self)
        candidates = self.search([
            ('state', '=', 'signed'),
            ('end_date', '!=', False),
            ('end_date', '>=', today),
            ('expiry_reminder_sent', '=', False),
        ])
        due = candidates.filtered(
            lambda r: r.end_date <= today + timedelta(days=r.notice_days or 30))
        for rec in due:
            user = rec.user_id or self.env.user
            env = _lang_env(rec, user)
            end = format_date(env, rec.end_date)
            rec.activity_schedule(
                'l10n_ua_agreement.mail_activity_agreement_expiry',
                date_deadline=rec.end_date,
                user_id=user.id,
                summary=(env._('Ends on %s: it will be renewed automatically', end)
                         if rec.auto_renew else
                         env._('Ends on %s: decide on renewal', end)),
            )
        due.expiry_reminder_sent = True

    # ------------------------------------------------------------------
    # Текст договору
    # ------------------------------------------------------------------
    def action_generate_content(self):
        for rec in self:
            if not rec.template_id:
                raise UserError(_('Choose a template to generate the agreement text.'))
            if rec.state not in ('draft',):
                raise UserError(_('The text can be regenerated only in a draft agreement.'))
            rec.content = rec.template_id._render(rec)
            if rec.template_id:
                rec.message_post(body=_('Text generated from template «%s».', rec.template_id.name))

    def _amount_in_words(self, amount=None):
        """Сума прописом українською: «двісті сорок тисяч гривень, 00 копійок».

        Ядро (currency.amount_to_text) бере назву валюти з currency_unit_label,
        у якої немає українського перекладу («Hryvnia», «Dollars»), і пише кожне
        слово з великої. num2words знає українські відмінки гривні, долара,
        євро тощо, тож спершу йдемо через нього.
        """
        self.ensure_one()
        amount = self.amount_total if amount is None else amount
        try:
            from num2words import num2words
            words = num2words(amount or 0.0, lang='uk', to='currency',
                              currency=self.currency_id.name)
        except Exception:  # noqa: BLE001 — валюти немає в num2words
            currency = self.currency_id
            if 'uk_UA' in dict(self.env['res.lang'].get_installed()):
                currency = currency.with_context(lang='uk_UA')
            words = (currency.amount_to_text(amount or 0.0) or '').lower()
        return words[:1].upper() + words[1:]

    def action_view_obligations(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Obligations'),
            'res_model': 'l10n_ua.agreement.obligation',
            'view_mode': 'list,calendar,form',
            'domain': [('agreement_id', '=', self.id)],
            'context': {'default_agreement_id': self.id},
        }

    # ------------------------------------------------------------------
    # КЕП (l10n_ua_sign): підпис нашої сторони в браузері
    # ------------------------------------------------------------------
    def _agreement_pdf(self):
        self.ensure_one()
        pdf, _dummy = self.env['ir.actions.report']._render_qweb_pdf(
            'l10n_ua_agreement.action_report_agreement', res_ids=self.ids)
        return pdf

    def _agreement_filename(self):
        self.ensure_one()
        safe = ''.join(c if c.isalnum() or c in '-_' else '_' for c in self.code or 'agreement')
        return f'{safe}.pdf'

    def action_sign_kep(self):
        self.ensure_one()
        if self.state not in ('draft', 'to_sign'):
            raise UserError(_('Only a draft agreement or one to sign can be signed.'))
        if self.state == 'draft' and self.agreement_type_id.approval_step_ids:
            raise UserError(_('Agreements of this type are approved before signing: '
                              'send the agreement for approval first.'))
        return self.action_kep_sign()

    def kep_prepare_signing(self):
        self.ensure_one()
        return {
            'auth_subject': None,
            'submit_label': _('Sign the agreement'),
            'documents': [{
                'name': 'agreement',
                'data_b64': base64.b64encode(self._agreement_pdf()).decode(),
                'format': 'cades',
                'filename': self._agreement_filename(),
            }],
        }

    def kep_submit_signed(self, signed, auth_signature=None):
        self.ensure_one()
        signature = signed.get('agreement')
        if not signature:
            raise UserError(_('No signature was received for the agreement.'))
        filename = f'{self._agreement_filename()}.p7s'
        self.write({
            'kep_signature': signature,
            'kep_signature_filename': filename,
            'kep_signed_by_id': self.env.user.id,
            'kep_signed_on': fields.Datetime.now(),
            'state': 'to_sign' if self.state == 'draft' else self.state,
        })
        self.message_post(
            body=_('Signed with КЕП by %s.', self.env.user.name),
            attachments=[(filename, base64.b64decode(signature))],
        )
        return {'receipt': _('The agreement is signed with КЕП.')}

    # ------------------------------------------------------------------
    # Друк, додаткові угоди, продажі
    # ------------------------------------------------------------------
    def action_open_print_wizard(self):
        """Майстер друку: договір чи акт, PDF чи DOCX."""
        document = self.env.context.get('print_document') or 'agreement'
        return {
            'type': 'ir.actions.act_window',
            'name': _('Print'),
            'res_model': 'l10n_ua.agreement.print.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_agreement_ids': [fields.Command.set(self.ids)],
                'default_document': document,
            },
        }

    def action_print_act(self):
        return self.with_context(print_document='act').action_open_print_wizard()

    def action_add_amendment(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Amendment'),
            'res_model': 'l10n_ua.agreement',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_parent_id': self.id,
                'default_partner_id': self.partner_id.id,
                'default_direction': self.direction,
                'default_agreement_type_id': self.agreement_type_id.id,
                'default_currency_id': self.currency_id.id,
                'default_name': self.name,
            },
        }

    def action_view_amendments(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Amendments'),
            'res_model': 'l10n_ua.agreement',
            'view_mode': 'list,form',
            'domain': [('parent_id', '=', self.id)],
            'context': {'default_parent_id': self.id, 'default_partner_id': self.partner_id.id},
        }

    def action_view_sale_orders(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('sale.action_quotations_with_onboarding')
        action.update({
            'domain': [('l10n_ua_agreement_id', '=', self.id)],
            'context': {
                'default_l10n_ua_agreement_id': self.id,
                'default_partner_id': self.partner_id.id,
            },
        })
        return action
