from odoo import fields, models


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    l10n_ua_agreement_id = fields.Many2one(
        'l10n_ua.agreement',
        string='Agreement',
        ondelete='restrict',
        tracking=True,
        copy=False,
        index='btree_not_null',
        domain="[('commercial_partner_id', '=', l10n_ua_commercial_partner_id),"
               " ('direction', '=', 'purchase'), ('state', 'in', ('to_sign', 'signed')),"
               " ('company_id', '=', company_id)]",
    )
    l10n_ua_commercial_partner_id = fields.Many2one(
        related='partner_id.commercial_partner_id', string='Commercial Partner')

    def _prepare_invoice(self):
        """Пробросити договір із замовлення в рахунок постачальника.

        Поле договору на ``account.move`` додає ``l10n_ua_agreement_account``,
        який може бути не встановлений, тож перевіряємо через ``_fields``.
        """
        vals = super()._prepare_invoice()
        if self.l10n_ua_agreement_id and 'l10n_ua_agreement_id' in self.env['account.move']._fields:
            vals['l10n_ua_agreement_id'] = self.l10n_ua_agreement_id.id
        return vals
