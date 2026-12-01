from odoo import models, fields, api, _
from odoo.exceptions import AccessError

# Template text is rendered server-side with QWeb (see
# wizard/hr_order_template_wizard.py), and QWeb expressions are Python.
# Whoever can edit a template can therefore run code on the server, so only
# system administrators may change these fields.
PROTECTED_TEMPLATE_FIELDS = ('subject', 'body')


def check_template_editor(env, field_names, protected):
    """Raise AccessError unless the current user may edit rendered template text.

    Module data loading and code running with sudo() pass (env.su); every
    real user must be a member of base.group_system.
    """
    if env.su or not set(field_names) & set(protected):
        return
    if not env.user.has_group('base.group_system'):
        raise AccessError(_(
            "Only system administrators can edit document templates: "
            "their text is rendered on the server."
        ))


class HrOrderTemplate(models.Model):
    _name = 'hr.order.template'
    _description = 'HR Order Template'
    _order = 'sequence, name'

    name = fields.Char(string='Template Name', required=True)
    sequence = fields.Integer(string='Sequence', default=10)
    order_type = fields.Selection([
        ('hiring', 'Hiring'),
        ('dismissal', 'Dismissal'),
        ('transfer', 'Transfer'),
        ('vacation', 'Vacation'),
        ('bonus', 'Bonus'),
        ('sick_leave', 'Sick Leave'),
        ('business_trip', 'Business Trip'),
        ('other', 'Other'),
    ], string='Order Type', required=True)

    subject = fields.Char(string='Subject')
    body = fields.Html(string='Body', sanitize=False)
    active = fields.Boolean(string='Active', default=True)

    notes = fields.Text(string='Notes')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            check_template_editor(self.env, vals, PROTECTED_TEMPLATE_FIELDS)
        return super().create(vals_list)

    def write(self, vals):
        check_template_editor(self.env, vals, PROTECTED_TEMPLATE_FIELDS)
        return super().write(vals)

    def update_field_translations(self, field_name, translations, *args, **kwargs):
        check_template_editor(self.env, [field_name], PROTECTED_TEMPLATE_FIELDS)
        return super().update_field_translations(field_name, translations, *args, **kwargs)
