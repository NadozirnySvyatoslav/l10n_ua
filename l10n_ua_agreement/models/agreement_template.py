import logging

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import format_date

from ..tools.safe_template import UnsafeTemplateError, check_template
from .agreement_type import DIRECTIONS

_logger = logging.getLogger(__name__)

# Текст шаблонів і типових умов рендериться на сервері QWeb-ом, а вирази QWeb —
# це Python. Тому редагувати його може лише системний адміністратор, а перед
# збереженням і рендером текст перевіряється за білим списком
# (tools/safe_template.py), як у шаблонах кадрових наказів.
TEMPLATE_CALLS = frozenset({
    'format_date', 'format_date_ua', 'format_amount', 'amount_words', 'address', 'len'})
# str.upper() для назв сторін у реквізитах; методу з такою назвою на записах немає.
TEMPLATE_METHODS = frozenset({'upper'})

MONTHS_GENITIVE = {
    1: 'січня', 2: 'лютого', 3: 'березня', 4: 'квітня', 5: 'травня', 6: 'червня',
    7: 'липня', 8: 'серпня', 9: 'вересня', 10: 'жовтня', 11: 'листопада', 12: 'грудня',
}

CLAUSE_CATEGORIES = [
    ('subject', 'Subject'),
    ('price', 'Price and Payment'),
    ('delivery', 'Delivery and Acceptance'),
    ('quality', 'Quality and Warranty'),
    ('rights', 'Rights and Obligations'),
    ('liability', 'Liability'),
    ('force_majeure', 'Force Majeure'),
    ('confidentiality', 'Confidentiality'),
    ('disputes', 'Disputes'),
    ('term', 'Term and Termination'),
    ('anticorruption', 'Anti-corruption'),
    ('final', 'Final Provisions'),
    ('other', 'Other'),
]


def check_template_editor(env, field_names, protected):
    """AccessError, якщо поточний користувач не може правити текст шаблону.

    Завантаження даних модуля і код під sudo() проходять (env.su); кожен
    справжній користувач має бути в base.group_system.
    """
    if env.su or not set(field_names) & set(protected):
        return
    if not env.user.has_group('base.group_system'):
        raise AccessError(env._(
            "Only system administrators can edit agreement templates and clauses: "
            "their text is rendered on the server."
        ))


def _check_texts(records, field_names):
    for rec in records:
        for fname in field_names:
            text = rec[fname]
            if not text:
                continue
            try:
                check_template(str(text), TEMPLATE_CALLS, TEMPLATE_METHODS)
            except UnsafeTemplateError as e:
                raise ValidationError(records.env._(
                    "%(name)s contains an expression that is not allowed: %(error)s",
                    name=rec.display_name, error=e)) from e


class L10nUaAgreementClause(models.Model):
    _name = 'l10n_ua.agreement.clause'
    _description = 'Agreement Clause'
    _order = 'sequence, id'

    _PROTECTED = ('body',)

    name = fields.Char(string='Section Title', required=True,
                       help='Printed as the numbered section heading.')
    sequence = fields.Integer(default=10,
                              help='Sections of a template follow this order.')
    category = fields.Selection(CLAUSE_CATEGORIES, required=True, default='other')
    direction = fields.Selection(
        DIRECTIONS, string='Direction',
        help='Leave empty for a clause that fits agreements with customers and vendors.')
    body = fields.Html(
        string='Text', sanitize=False,
        help='QWeb: the same values as in templates are available '
             '(agreement, company, partner, contractor, customer…).')
    active = fields.Boolean(default=True)
    note = fields.Text(string='Usage Note',
                       help='When to use the clause; not printed.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            check_template_editor(self.env, vals, self._PROTECTED)
        return super().create(vals_list)

    def write(self, vals):
        check_template_editor(self.env, vals, self._PROTECTED)
        return super().write(vals)

    @api.constrains('body')
    def _check_body(self):
        _check_texts(self, ['body'])


class L10nUaAgreementTemplate(models.Model):
    _name = 'l10n_ua.agreement.template'
    _description = 'Agreement Template'
    _order = 'sequence, name'

    _PROTECTED = ('header', 'footer')

    name = fields.Char(string='Template Name', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    direction = fields.Selection(DIRECTIONS, required=True, default='sale')
    agreement_type_ids = fields.Many2many(
        'l10n_ua.agreement.type', string='Agreement Types',
        help='The template is offered for agreements of these types; '
             'leave empty to offer it for every type of its direction.')
    for_amendment = fields.Boolean(
        string='For Amendments',
        help='Offered for amendments (додаткові угоди) instead of main agreements.')
    contractor_role = fields.Char(
        string='Seller / Contractor Role', default='Виконавець', required=True,
        help='How the party that supplies goods or performs services is called '
             'in the text: Постачальник, Продавець, Виконавець, Підрядник…')
    contractor_role_gen = fields.Char(
        string='Seller Role (genitive)', default='Виконавця', required=True,
        help='Кого? — Постачальника, Виконавця…')
    contractor_role_dat = fields.Char(
        string='Seller Role (dative)', default='Виконавцю', required=True,
        help='Кому? — Постачальнику, Виконавцю…')
    customer_role = fields.Char(
        string='Buyer / Customer Role', default='Замовник', required=True,
        help='How the other party is called: Покупець, Замовник…')
    customer_role_gen = fields.Char(
        string='Buyer Role (genitive)', default='Замовника', required=True,
        help='Кого? — Покупця, Замовника…')
    customer_role_dat = fields.Char(
        string='Buyer Role (dative)', default='Замовнику', required=True,
        help='Кому? — Покупцю, Замовнику…')
    header = fields.Html(
        string='Header', sanitize=False,
        help='Title and preamble: the parties and their signatories.')
    clause_ids = fields.Many2many(
        'l10n_ua.agreement.clause', string='Sections',
        help='Numbered sections of the agreement, in the order of their sequence.')
    footer = fields.Html(
        string='Footer', sanitize=False,
        help='Details and signatures of the parties.')
    note = fields.Text(string='Usage Note')
    agreement_count = fields.Integer(compute='_compute_agreement_count')

    def _compute_agreement_count(self):
        counts = dict(self.env['l10n_ua.agreement']._read_group(
            [('template_id', 'in', self.ids)], ['template_id'], ['__count']))
        for rec in self:
            rec.agreement_count = counts.get(rec, 0)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            check_template_editor(self.env, vals, self._PROTECTED)
        return super().create(vals_list)

    def write(self, vals):
        check_template_editor(self.env, vals, self._PROTECTED)
        return super().write(vals)

    def update_field_translations(self, field_name, translations, *args, **kwargs):
        check_template_editor(self.env, [field_name], self._PROTECTED)
        return super().update_field_translations(field_name, translations, *args, **kwargs)

    @api.constrains('header', 'footer')
    def _check_texts(self):
        _check_texts(self, ['header', 'footer'])

    # ------------------------------------------------------------------
    # Рендер
    # ------------------------------------------------------------------
    def _render_context(self, agreement):
        company = agreement.company_id
        partner = agreement.partner_id.commercial_partner_id or agreement.partner_id
        us = company.partner_id
        # У договорі з постачальником виконавець (продавець) — контрагент.
        contractor, customer = (us, partner) if agreement.direction == 'sale' else (partner, us)
        ours = (agreement.our_signatory, agreement.our_signatory_basis,
                agreement.our_signature_name)
        theirs = (agreement.partner_signatory, agreement.partner_signatory_basis,
                  agreement.partner_signature_name)
        (c_sign, c_basis, c_name), (b_sign, b_basis, b_name) = (
            (ours, theirs) if agreement.direction == 'sale' else (theirs, ours))
        return {
            'contractor_signature': c_name or '____________________',
            'customer_signature': b_name or '____________________',
            'contractor_role': self.contractor_role,
            'contractor_role_gen': self.contractor_role_gen,
            'contractor_role_dat': self.contractor_role_dat,
            'customer_role': self.customer_role,
            'customer_role_gen': self.customer_role_gen,
            'customer_role_dat': self.customer_role_dat,
            'contractor_signatory': c_sign or '____________________',
            'contractor_basis': c_basis or 'Статуту',
            'customer_signatory': b_sign or '____________________',
            'customer_basis': b_basis or 'Статуту',
            'agreement': agreement,
            'doc': agreement,
            'parent': agreement.parent_id,
            'company': company,
            'partner': partner,
            'contractor': contractor,
            'customer': customer,
            'format_date': lambda d: format_date(self.env, d) if d else '____________',
            'format_date_ua': format_date_ua,
            'amount_words': lambda amount=None: agreement._amount_in_words(amount),
            'format_amount': lambda amount=None: format_amount_ua(
                agreement.amount_total if amount is None else amount, agreement.currency_id),
            'address': partner_address,
        }

    def _render_text(self, text, values, what):
        try:
            element = check_template(str(text), TEMPLATE_CALLS, TEMPLATE_METHODS)
        except UnsafeTemplateError as e:
            raise UserError(_(
                "%(what)s contains an expression that is not allowed, so the text was "
                "not generated: %(error)s", what=what, error=e)) from e
        try:
            return Markup(self.env['ir.qweb']._render(element, values))
        except Exception as e:
            _logger.warning('Agreement template %s: rendering %s failed', self.id, what,
                            exc_info=True)
            raise UserError(_("%(what)s could not be rendered: %(error)s",
                              what=what, error=e)) from e

    def _render(self, agreement):
        """Повний текст договору: шапка, пронумеровані розділи, реквізити."""
        self.ensure_one()
        values = self._render_context(agreement)
        parts = []
        if self.header:
            parts.append(self._render_text(self.header, values, self.display_name))
        number = 0
        for clause in self.clause_ids.sorted(lambda c: (c.sequence, c.id)):
            if not clause.active or (clause.direction and clause.direction != agreement.direction):
                continue
            number += 1
            body = (self._render_text(clause.body, dict(values, n=number), clause.name)
                    if clause.body else Markup())
            parts.append(Markup(
                '<h4 class="o_agreement_section">%s. %s</h4><div class="o_agreement_section_body">%s</div>'
            ) % (number, clause.name.upper(), body))
        if self.footer:
            parts.append(self._render_text(self.footer, values, self.display_name))
        return Markup('\n').join(parts)


def format_amount_ua(amount, currency):
    """240 000,00 грн — розряди через пробіл, кома перед копійками."""
    text = f'{amount or 0.0:,.2f}'.replace(',', '\u00a0').replace('.', ',')
    symbol = 'грн' if currency.name == 'UAH' else currency.name
    return f'{text} {symbol}'


def partner_address(partner):
    """Адреса без назви контрагента: індекс, область, місто, вулиця."""
    parts = [partner.zip, partner.state_id.name, partner.city, partner.street, partner.street2]
    if partner.country_id and partner.country_id.code != 'UA':
        parts.insert(0, partner.country_id.name)
    return ', '.join(p for p in parts if p)


def format_date_ua(value):
    """«15» січня 2026 р."""
    if not value:
        return '«___» ____________ 20__ р.'
    return f'«{value.day:02d}» {MONTHS_GENITIVE[value.month]} {value.year} р.'
