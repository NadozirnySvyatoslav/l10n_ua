from odoo import api, fields, models


class L10nUaAgreement(models.Model):
    _inherit = 'l10n_ua.agreement'

    purchase_order_ids = fields.One2many(
        'purchase.order', 'l10n_ua_agreement_id', string='Purchase Orders')
    purchase_order_count = fields.Integer(compute='_compute_purchase_order_count')

    @api.depends('purchase_order_ids')
    def _compute_purchase_order_count(self):
        for rec in self:
            rec.purchase_order_count = len(rec.purchase_order_ids)

    def action_view_purchase_orders(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('purchase.purchase_rfq')
        action.update({
            'domain': [('l10n_ua_agreement_id', '=', self.id)],
            'context': {
                'default_l10n_ua_agreement_id': self.id,
                'default_partner_id': self.partner_id.id,
            },
        })
        return action
