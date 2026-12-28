from datetime import datetime, time

from odoo import api, fields, models

from odoo.addons.l10n_ua_agro_elevator.wizard.dashboard_tools import month_of
from odoo.addons.l10n_ua_feedmill.models.cost_scenario import margin_pct


class CustomerProfitability(models.TransientModel):
    """Profitability of customers, customer groups and products, from the
    posted customer invoices of the period down to each invoice line."""
    _name = 'l10n_ua.customer.profitability'
    _description = 'Прибутковість клієнтів'

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date_from = fields.Date(string='З', required=True,
                            default=lambda self: self._default_period()[0])
    date_to = fields.Date(string='По', required=True, default=lambda self: self._default_period()[1])
    line_ids = fields.One2many('l10n_ua.customer.profitability.line', 'report_id', string='Рядки')

    @api.model
    def _default_period(self):
        """The last month with customer invoices for goods, not an empty current one."""
        today = fields.Date.context_today(self)
        last = self.env['account.move.line'].search([
            ('move_id.move_type', '=', 'out_invoice'),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', 'product'),
            ('date', '<=', today),
            ('company_id', '=', self.env.company.id),
            ('product_id.is_storable', '=', True),
        ], order='date desc, id desc', limit=1)
        return month_of(last.date or today, today)

    @api.model
    def action_open_latest(self):
        """Open the report at once; the period is changed from its header."""
        return self.create({}).action_compute()

    def _invoice_lines(self):
        return self.env['account.move.line'].search([
            ('move_id.move_type', 'in', ('out_invoice', 'out_refund')),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', 'product'),
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
            ('company_id', '=', self.company_id.id),
            ('product_id.is_storable', '=', True),
        ])

    @api.model
    def _unit_costs(self, sale_lines):
        """(planned, actual, status) cost of 1 unit delivered for the sale lines:
        planned = value of the delivery moves (batches valued at planned
        conversion), actual = actual cost of those batches after the month of
        their production was closed."""
        moves = sale_lines.move_ids.filtered(lambda m: m.state == 'done' and m.picking_code == 'outgoing')
        qty = value = actual = 0.0
        closed = True
        for move in moves:
            move_qty = move.product_uom._compute_quantity(move.quantity, move.product_id.uom_id)
            if not move_qty:
                continue
            qty += move_qty
            value += move.value
            for ml in move.move_line_ids:
                lot = ml.lot_id
                ml_qty = ml.quantity_product_uom
                if lot and lot.l10n_ua_cost_status == 'actual':
                    actual += ml_qty * lot.l10n_ua_actual_unit_cost
                else:
                    closed = False
                    actual += move.value * ml_qty / move_qty
        if not qty:
            return 0.0, 0.0, False
        return value / qty, actual / qty, 'actual' if closed else 'planned'

    def action_compute(self):
        self.ensure_one()
        self.line_ids.unlink()
        vals = []
        for aml in self._invoice_lines():
            move = aml.move_id
            sign = -1 if move.move_type == 'out_refund' else 1
            partner = move.partner_id.commercial_partner_id
            group = partner.l10n_ua_customer_group_id
            qty = aml.product_uom_id._compute_quantity(aml.quantity, aml.product_id.uom_id) * sign
            revenue = -aml.balance
            gross = aml.quantity * aml.price_unit * sign
            planned_unit, actual_unit, status = self._unit_costs(aml.sale_line_ids)
            if not planned_unit:
                planned_unit = actual_unit = aml.product_id.standard_price
                status = 'planned'
            order = aml.sale_line_ids.order_id[:1]
            delivery_rate = partner.l10n_ua_delivery_cost_per_t if (order and order.l10n_ua_own_delivery) else 0.0
            term_days = (move.invoice_date_due - move.invoice_date).days \
                if move.invoice_date_due and move.invoice_date else 0
            financing = revenue * (group.financing_rate or 0.0) / 100.0 * max(term_days, 0) / 365.0
            vals.append({
                'report_id': self.id,
                'move_id': move.id,
                'date': move.invoice_date or move.date,
                'partner_id': partner.id,
                'group_id': group.id,
                'product_id': aml.product_id.id,
                'quantity': qty,
                'gross_amount': gross,
                'discount_amount': gross - revenue,
                'revenue': revenue,
                'cogs_planned': qty * planned_unit,
                'cogs_actual': qty * actual_unit,
                'cost_status': status,
                'delivery_cost': qty * delivery_rate,
                'term_days': term_days,
                'financing_cost': financing,
                'target_margin': group.target_margin,
            })
        self.env['l10n_ua.customer.profitability.line'].create(vals)
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Прибутковість клієнтів %(from)s — %(to)s', **{
                'from': self.date_from.strftime('%d.%m.%Y'), 'to': self.date_to.strftime('%d.%m.%Y')}),
            'res_model': 'l10n_ua.customer.profitability.line',
            # The list first: it shows the margin % and the gap to the target,
            # which the pivot cannot sum
            'view_mode': 'list,pivot,graph',
            'domain': [('report_id', '=', self.id)],
            'target': 'current',
        }


class CustomerProfitabilityLine(models.TransientModel):
    _name = 'l10n_ua.customer.profitability.line'
    _description = 'Прибутковість: рядок рахунку'
    _order = 'date, id'

    report_id = fields.Many2one('l10n_ua.customer.profitability', required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='report_id.currency_id')
    move_id = fields.Many2one('account.move', string='Рахунок')
    date = fields.Date(string='Дата')
    partner_id = fields.Many2one('res.partner', string='Клієнт')
    group_id = fields.Many2one('l10n_ua.customer.group', string='Група клієнтів')
    product_id = fields.Many2one('product.product', string='Продукт')
    quantity = fields.Float(string='Обсяг, т', digits=(16, 3))
    gross_amount = fields.Monetary(string='Виручка за прайсом')
    discount_amount = fields.Monetary(string='Знижки')
    revenue = fields.Monetary(string='Виручка')
    cost_status = fields.Selection(
        [('planned', 'Планова'), ('actual', 'Фактична')], string='Собівартість', aggregator=None)
    cogs_planned = fields.Monetary(string='Собівартість (планова)')
    cogs_actual = fields.Monetary(string='Собівартість (фактична)')
    gross_margin = fields.Monetary(string='Валова маржа', compute='_compute_margin', store=True)
    delivery_cost = fields.Monetary(string='Доставка')
    term_days = fields.Integer(string='Відстрочка, днів', aggregator='avg')
    financing_cost = fields.Monetary(string='Вартість відстрочки')
    net_margin = fields.Monetary(string='Маржа після прямих витрат', compute='_compute_margin', store=True)
    gross_margin_pct = fields.Float(string='Валова маржа, %', digits=(5, 2), compute='_compute_margin',
                                    store=True, aggregator='avg')
    net_margin_pct = fields.Float(string='Маржа після прямих, %', digits=(5, 2), compute='_compute_margin',
                                  store=True, aggregator='avg')
    target_margin = fields.Float(string='Цільова маржа, %', digits=(5, 2), aggregator='avg')
    margin_gap = fields.Float(string='Відхилення від цільової, п.п.', digits=(5, 2), compute='_compute_margin',
                              store=True, aggregator='avg')

    @api.depends('revenue', 'cogs_actual', 'delivery_cost', 'financing_cost', 'target_margin')
    def _compute_margin(self):
        for line in self:
            line.gross_margin = line.revenue - line.cogs_actual
            line.net_margin = line.gross_margin - line.delivery_cost - line.financing_cost
            line.gross_margin_pct = 100.0 * line.gross_margin / line.revenue if line.revenue else 0.0
            line.net_margin_pct = 100.0 * line.net_margin / line.revenue if line.revenue else 0.0
            line.margin_gap = line.gross_margin_pct - line.target_margin if line.target_margin else 0.0

    def action_open_document(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'account.move', 'res_id': self.move_id.id,
                'view_mode': 'form'}
