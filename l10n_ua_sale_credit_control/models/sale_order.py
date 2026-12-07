from odoo import api, fields, models
from odoo.exceptions import UserError


class AccountPaymentTerm(models.Model):
    _inherit = 'account.payment.term'

    l10n_ua_prepayment = fields.Boolean(
        string='Передоплата',
        help='Відвантаження можливе лише після повної оплати замовлення.')


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    l10n_ua_customer_group_id = fields.Many2one(
        related='partner_id.commercial_partner_id.l10n_ua_customer_group_id', string='Група клієнтів', store=True)
    l10n_ua_credit_block_reason = fields.Text(
        string='Кредитне блокування', compute='_compute_l10n_ua_credit_block')
    l10n_ua_credit_blocked = fields.Boolean(string='Заблоковано', compute='_compute_l10n_ua_credit_block')
    l10n_ua_credit_release_ids = fields.One2many(
        'l10n_ua.credit.release', 'sale_order_id', string='Дозволи на відвантаження')
    l10n_ua_credit_release_count = fields.Integer(compute='_compute_l10n_ua_credit_block')
    l10n_ua_paid_amount = fields.Monetary(string='Оплачено', compute='_compute_l10n_ua_paid_amount')

    def _l10n_ua_valid_release(self):
        self.ensure_one()
        return self.l10n_ua_credit_release_ids.filtered(lambda r: r._is_valid())[:1]

    def _l10n_ua_credit_reasons(self, amount=None, at_delivery=False):
        self.ensure_one()
        partner = self.partner_id.commercial_partner_id
        if amount is None:
            amount = self.amount_total if self.state in ('draft', 'sent') else self.amount_to_invoice
        # This order is counted through `amount` only (whole order on
        # confirmation, the delivered part on shipment).
        reasons = partner._l10n_ua_credit_reasons(amount, exclude_orders=self)
        if at_delivery and self.payment_term_id.l10n_ua_prepayment and \
                self.currency_id.compare_amounts(self.l10n_ua_paid_amount, self.amount_total) < 0:
            reasons.append(self.env._(
                'Умови — 100%% передоплата: оплачено %(paid)s з %(total)s',
                paid=self.currency_id.format(self.l10n_ua_paid_amount),
                total=self.currency_id.format(self.amount_total)))
        return reasons

    @api.depends('partner_id', 'amount_total', 'state', 'l10n_ua_credit_release_ids.state')
    def _compute_l10n_ua_credit_block(self):
        for order in self:
            order.l10n_ua_credit_release_count = len(order.l10n_ua_credit_release_ids)
            if not order.partner_id or order.state not in ('draft', 'sent', 'sale') or not order.id:
                order.l10n_ua_credit_block_reason = False
                order.l10n_ua_credit_blocked = False
                continue
            reasons = order._l10n_ua_credit_reasons(at_delivery=order.state == 'sale')
            order.l10n_ua_credit_block_reason = '\n'.join(reasons) if reasons else False
            order.l10n_ua_credit_blocked = bool(reasons) and not order._l10n_ua_valid_release()

    def _compute_l10n_ua_paid_amount(self):
        for order in self:
            invoices = order.sudo().invoice_ids.filtered(
                lambda m: m.state == 'posted' and m.move_type == 'out_invoice')
            paid = sum(inv.amount_total - inv.amount_residual for inv in invoices)
            # Advances not yet matched to an invoice
            advances = self.env['account.move.line'].sudo().search([
                ('partner_id', 'child_of', order.partner_id.commercial_partner_id.id),
                ('account_type', '=', 'asset_receivable'),
                ('parent_state', '=', 'posted'),
                ('reconciled', '=', False),
                ('amount_residual', '<', 0),
            ])
            order.l10n_ua_paid_amount = paid - sum(advances.mapped('amount_residual'))

    def _l10n_ua_check_credit(self, amount=None, at_delivery=False):
        for order in self:
            reasons = order._l10n_ua_credit_reasons(amount=amount, at_delivery=at_delivery)
            if reasons and not order._l10n_ua_valid_release():
                raise UserError(self.env._(
                    'Замовлення %(order)s клієнта %(partner)s заблоковано:\n• %(reasons)s\n\n'
                    'Створіть запит на розблокування (кнопка «Запит на розблокування» в замовленні) — '
                    'рішення ухвалює фінансовий контролер.',
                    order=order.name, partner=order.partner_id.commercial_partner_id.display_name,
                    reasons='\n• '.join(reasons)))

    def action_confirm(self):
        if not self.env.context.get('l10n_ua_skip_credit_check'):
            self._l10n_ua_check_credit()
        return super().action_confirm()

    def action_l10n_ua_request_release(self):
        self.ensure_one()
        release = self.env['l10n_ua.credit.release'].create({
            'partner_id': self.partner_id.commercial_partner_id.id,
            'sale_order_id': self.id,
            'amount': self.amount_total,
            'company_id': self.company_id.id,
            'reason': self.env._('Відвантаження за замовленням %s', self.name),
        })
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'l10n_ua.credit.release',
            'res_id': release.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_l10n_ua_open_releases(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Дозволи на відвантаження'),
            'res_model': 'l10n_ua.credit.release',
            'view_mode': 'list,form',
            'domain': [('sale_order_id', '=', self.id)],
            'context': {'default_sale_order_id': self.id, 'default_partner_id': self.partner_id.commercial_partner_id.id},
        }
