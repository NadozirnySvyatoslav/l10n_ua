from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

DIRECTIONS = [('sale', 'With a Customer'), ('purchase', 'With a Vendor')]


class L10nUaAgreementType(models.Model):
    _name = 'l10n_ua.agreement.type'
    _description = 'Agreement Type'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    direction = fields.Selection(DIRECTIONS, required=True, default='sale')
    subject_template = fields.Html(
        string='Subject Template',
        translate=True,
        help='Text put into the subject of a new agreement of this type; '
             'edit it in the agreement as needed.',
    )

    # --- Журнал реєстрації ---
    sequence_id = fields.Many2one(
        'ir.sequence', string='Registration Journal', copy=False,
        help='Numbers agreements of this type. Leave empty to use the common '
             'agreement sequence.')
    sequence_prefix = fields.Char(
        string='Number Prefix', related='sequence_id.prefix', readonly=False)

    # --- Шаблон і умови за замовчуванням ---
    template_id = fields.Many2one(
        'l10n_ua.agreement.template', string='Default Template',
        domain="[('direction', '=', direction), ('for_amendment', '=', False)]",
        help='Proposed for new agreements of this type.')
    duration_months = fields.Integer(
        string='Default Term (months)',
        help='The end date of a new agreement is its start date plus this term. '
             '0: valid until the obligations are fulfilled.')
    auto_renew = fields.Boolean(
        string='Auto-renewal',
        help='Proposed for new agreements: on the end date the agreement is '
             'extended unless a party declares otherwise.')
    renewal_months = fields.Integer(string='Renewal Term (months)', default=12)
    notice_days = fields.Integer(
        string='Notice Period (days)', default=30,
        help='How many days before the end date the responsible person is '
             'reminded to decide on renewal.')
    approval_step_ids = fields.One2many(
        'l10n_ua.agreement.type.approval', 'agreement_type_id',
        string='Approval Route',
        help='Who approves (візує) agreements of this type before signing. '
             'Without steps an agreement goes straight to signing.')
    agreement_count = fields.Integer(compute='_compute_agreement_count')

    def _compute_agreement_count(self):
        counts = dict(self.env['l10n_ua.agreement']._read_group(
            [('agreement_type_id', 'in', self.ids)], ['agreement_type_id'], ['__count']))
        for rec in self:
            rec.agreement_count = counts.get(rec, 0)

    def action_create_sequence(self):
        """Окремий журнал реєстрації для типу договору."""
        for rec in self.filtered(lambda t: not t.sequence_id):
            rec.sequence_id = self.env['ir.sequence'].sudo().create({
                'name': _('Agreements: %s', rec.name),
                'code': False,
                'prefix': '%(year)s/',
                'padding': 3,
                'company_id': False,
                'use_date_range': True,
            })

    def action_view_agreements(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'l10n_ua_agreement.l10n_ua_agreement_action')
        action.update({
            'domain': [('agreement_type_id', '=', self.id)],
            'context': {'default_agreement_type_id': self.id},
        })
        return action


class L10nUaAgreementTypeApproval(models.Model):
    _name = 'l10n_ua.agreement.type.approval'
    _description = 'Agreement Approval Step'
    _order = 'sequence, id'

    agreement_type_id = fields.Many2one(
        'l10n_ua.agreement.type', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(
        default=10,
        help='Steps with the same sequence are approved in parallel; '
             'the next ones wait until they are all approved.')
    name = fields.Char(string='Step', required=True,
                       help='For example: Legal department, Chief accountant.')
    user_id = fields.Many2one('res.users', string='Approver')
    group_id = fields.Many2one(
        'res.groups', string='Approver Group',
        help='Any member of the group may approve the step.')
    min_amount = fields.Monetary(
        string='From Amount', currency_field='company_currency_id',
        help='The step applies only to agreements of at least this amount; '
             '0: always.')
    company_currency_id = fields.Many2one(
        'res.currency', default=lambda self: self.env.company.currency_id)

    @api.constrains('user_id', 'group_id')
    def _check_approver(self):
        for rec in self:
            if not rec.user_id and not rec.group_id:
                raise ValidationError(
                    _('Approval step "%s" needs an approver or an approver group.', rec.name))
