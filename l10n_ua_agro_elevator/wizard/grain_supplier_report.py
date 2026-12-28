from datetime import datetime, time

from odoo import api, fields, models

from .dashboard_tools import fmt, month_of

# (key, label, colour) of the parts of the cost of one tonne
COMPONENTS = [
    ('unit_price', 'Ціна з поля', '#2F855A'),
    ('unit_acceptance', 'Доставка, приймання, аналіз', '#2B6CB0'),
    ('unit_processing', 'Очищення і сушіння (без вартості відходів)', '#B7791F'),
    ('unit_loss', 'Втрата ваги', '#C05621'),
]


class GrainSupplierReport(models.TransientModel):
    """Cost of a tonne of grain by supplier: from the field price to the cost
    after cleaning and drying, with drill-down to receipts and batches."""
    _name = 'l10n_ua.grain.supplier.report'
    _description = 'Вартість зерна за постачальниками'

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    product_id = fields.Many2one(
        'product.product', string='Культура', required=True, domain="[('l10n_ua_is_grain', '=', True)]")
    date_from = fields.Date(string='Приймання з', required=True, default=lambda self: self._default_period()[0])
    date_to = fields.Date(string='по', required=True, default=lambda self: self._default_period()[1])
    harvest_year = fields.Integer(string='Рік урожаю', help='0 — усі урожаї.')
    line_ids = fields.One2many('l10n_ua.grain.supplier.report.line', 'report_id', string='Постачальники')
    dashboard = fields.Html(string='Наочно', readonly=True, sanitize=False)

    @api.depends('product_id', 'date_from', 'date_to')
    def _compute_display_name(self):
        for rec in self:
            name = self.env._('Вартість зерна за постачальниками')
            if rec.product_id and rec.date_from and rec.date_to:
                name = f'{name}: {rec.product_id.name}, {rec.date_from:%d.%m.%Y}–{rec.date_to:%d.%m.%Y}'
            rec.display_name = name

    @api.model
    def _last_receipt(self):
        return self.env['l10n_ua.elevator.receipt'].search([
            ('state', '=', 'done'), ('company_id', '=', self.env.company.id),
        ], order='date desc, id desc', limit=1)

    @api.model
    def _default_period(self):
        today = fields.Date.context_today(self)
        last = self._last_receipt()
        return month_of(fields.Datetime.context_timestamp(self, last.date).date() if last else today, today)

    @api.model
    def action_open_latest(self):
        """Open the report already computed for the last month with receipts."""
        last = self._last_receipt()
        report = self
        if last:
            report = self.create({'product_id': last.product_id.id})
            report.action_compute()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Вартість зерна за постачальниками'),
            'res_model': self._name,
            'res_id': report.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _receipt_domain(self):
        self.ensure_one()
        domain = [
            ('state', '=', 'done'),
            ('company_id', '=', self.company_id.id),
            ('product_id', '=', self.product_id.id),
            ('date', '>=', datetime.combine(self.date_from, time.min)),
            ('date', '<=', datetime.combine(self.date_to, time.max)),
        ]
        if self.harvest_year:
            domain.append(('harvest_year', '=', self.harvest_year))
        return domain

    def action_compute(self):
        self.ensure_one()
        self.line_ids.unlink()
        receipts = self.env['l10n_ua.elevator.receipt'].search(self._receipt_domain())
        processings = self.env['l10n_ua.elevator.processing'].search([
            ('lot_id', 'in', receipts.lot_id.ids), ('state', '=', 'done')])
        data = {}
        # Access is checked by the searches above; sudo only reads the order
        # prices for elevator staff who have no access to purchases.
        for receipt in receipts.sudo():
            vals = data.setdefault(receipt.partner_id.commercial_partner_id.id, {
                'net_qty': 0.0, 'final_qty': 0.0, 'purchase_amount': 0.0, 'acceptance_amount': 0.0,
                'processing_amount': 0.0, 'waste_amount': 0.0, 'storage_amount': 0.0,
                'receipt_ids': [], 'lot_ids': [],
            })
            done = processings.sudo().filtered(lambda p: p.lot_id == receipt.lot_id)
            vals['net_qty'] += receipt.net_weight
            vals['final_qty'] += receipt.net_weight - sum(done.mapped('waste_qty')) - sum(done.mapped('shrink_qty'))
            vals['purchase_amount'] += receipt.purchase_amount
            vals['waste_amount'] += sum(done.mapped('waste_value'))
            for cost in receipt.lot_id.l10n_ua_cost_ids:
                if cost.operation in ('cleaning', 'drying'):
                    vals['processing_amount'] += cost.amount
                elif cost.operation == 'storage':
                    vals['storage_amount'] += cost.amount
                elif cost.receipt_id:
                    vals['acceptance_amount'] += cost.amount
            vals['receipt_ids'].append(receipt.id)
            vals['lot_ids'].append(receipt.lot_id.id)
        self.env['l10n_ua.grain.supplier.report.line'].create([
            dict(vals, report_id=self.id, partner_id=partner_id,
                 receipt_ids=[(6, 0, vals['receipt_ids'])], lot_ids=[(6, 0, vals['lot_ids'])])
            for partner_id, vals in data.items()])
        self.dashboard = self.env['ir.qweb']._render(
            'l10n_ua_agro_elevator.grain_supplier_dashboard', self._dashboard_values()) if data else False
        return False

    def _dashboard_values(self):
        self.ensure_one()
        lines = self.line_ids.sorted('unit_cost')
        final_qty = sum(lines.mapped('final_qty'))
        net_qty = sum(lines.mapped('net_qty'))
        total = sum(lines.mapped('total_amount'))
        average = total / final_qty if final_qty else 0.0
        scale = max(lines.mapped('unit_cost') + [1.0])
        return {
            'fmt': fmt,
            'components': COMPONENTS,
            'net_qty': net_qty,
            'final_qty': final_qty,
            'total': total,
            'average': average,
            'field_price': sum(lines.mapped('purchase_amount')) / net_qty if net_qty else 0.0,
            'rows': [{
                'name': line.partner_id.display_name,
                'unit_cost': line.unit_cost,
                'gap': line.unit_cost - average,
                'values': [round(line[key]) for key, _label, _color in COMPONENTS],
                'parts': [{
                    'label': label, 'color': color, 'value': line[key],
                    'pct': 100.0 * max(line[key], 0.0) / scale,
                } for key, label, color in COMPONENTS if line[key]],
            } for line in lines],
        }


class GrainSupplierReportLine(models.TransientModel):
    _name = 'l10n_ua.grain.supplier.report.line'
    _description = 'Вартість зерна: постачальник'
    _order = 'partner_id'

    report_id = fields.Many2one('l10n_ua.grain.supplier.report', required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='report_id.currency_id')
    partner_id = fields.Many2one('res.partner', string='Постачальник')
    net_qty = fields.Float(string='Прийнято, т', digits=(16, 3))
    final_qty = fields.Float(string='Після доробки, т', digits=(16, 3))
    purchase_amount = fields.Monetary(string='Закупівля')
    acceptance_amount = fields.Monetary(string='Доставка, приймання, аналіз')
    processing_amount = fields.Monetary(string='Очищення і сушіння')
    waste_amount = fields.Monetary(string='Вартість відходів (−)')
    storage_amount = fields.Monetary(
        string='Зберігання', help='Нараховане на партії зберігання; до вартості 1 т після доробки не входить.')
    total_amount = fields.Monetary(string='Вартість зерна', compute='_compute_units')
    field_price = fields.Monetary(string='Ціна з поля, грн/т', compute='_compute_units')
    unit_cost = fields.Monetary(string='Вартість 1 т після доробки', compute='_compute_units')
    unit_price = fields.Monetary(string='у т.ч. ціна з поля', compute='_compute_units')
    unit_acceptance = fields.Monetary(string='у т.ч. приймання', compute='_compute_units')
    unit_processing = fields.Monetary(string='у т.ч. доробка', compute='_compute_units')
    unit_loss = fields.Monetary(
        string='у т.ч. втрата ваги', compute='_compute_units',
        help='На скільки дорожчає 1 т, бо після очищення й сушіння зерна лишається менше.')
    receipt_ids = fields.Many2many('l10n_ua.elevator.receipt', string='Приймання')
    lot_ids = fields.Many2many('stock.lot', string='Партії')

    @api.depends('net_qty', 'final_qty', 'purchase_amount', 'acceptance_amount',
                 'processing_amount', 'waste_amount')
    def _compute_units(self):
        for line in self:
            net = line.net_qty
            line.total_amount = (line.purchase_amount + line.acceptance_amount
                                 + line.processing_amount - line.waste_amount)
            line.field_price = line.unit_price = line.purchase_amount / net if net else 0.0
            line.unit_acceptance = line.acceptance_amount / net if net else 0.0
            line.unit_processing = (line.processing_amount - line.waste_amount) / net if net else 0.0
            line.unit_cost = line.total_amount / line.final_qty if line.final_qty else 0.0
            line.unit_loss = line.unit_cost - line.total_amount / net if net else 0.0

    def _open(self, name, model, ids, view_mode='list,form'):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': f'{name}: {self.partner_id.display_name}',
            'res_model': model,
            'view_mode': view_mode,
            'domain': [('id', 'in', ids)],
        }

    def action_open_receipts(self):
        return self._open(self.env._('Приймання'), 'l10n_ua.elevator.receipt', self.receipt_ids.ids)

    def action_open_lots(self):
        return self._open(self.env._('Партії зерна'), 'stock.lot', self.lot_ids.ids)

    def action_open_costs(self):
        costs = self.env['l10n_ua.elevator.cost'].search([('lot_id', 'in', self.lot_ids.ids)])
        return self._open(self.env._('Витрати елеватора'), 'l10n_ua.elevator.cost', costs.ids, 'list,pivot')
