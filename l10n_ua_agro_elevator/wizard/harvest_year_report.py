from datetime import datetime, time, timedelta

from odoo import api, fields, models


class HarvestYearReport(models.TransientModel):
    """Separate economics of each harvest year of a grain, even when the
    grain of several years lies in one silo and goes to production mixed:
    the batches keep their harvest year and their own cost."""
    _name = 'l10n_ua.harvest.year.report'
    _description = 'Економіка урожаїв'

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    product_id = fields.Many2one(
        'product.product', string='Культура', required=True,
        domain="[('l10n_ua_is_grain', '=', True)]")
    date_from = fields.Date(string='З', required=True,
                            default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date(string='По', required=True, default=fields.Date.context_today)
    market_price = fields.Monetary(
        string='Ринкова ціна, грн/т', compute='_compute_market_price', store=True, readonly=False)
    line_ids = fields.One2many('l10n_ua.harvest.year.report.line', 'report_id', string='Урожаї')

    @api.depends('product_id', 'date_from', 'date_to')
    def _compute_display_name(self):
        for rec in self:
            name = self.env._('Економіка урожаїв')
            if rec.product_id and rec.date_from and rec.date_to:
                name = f'{name}: {rec.product_id.name}, {rec.date_from:%d.%m.%Y}–{rec.date_to:%d.%m.%Y}'
            rec.display_name = name

    @api.depends('product_id', 'date_to')
    def _compute_market_price(self):
        for rec in self:
            rec.market_price = self.env['l10n_ua.market.price']._get_price(
                rec.product_id, rec.date_to, rec.company_id) if rec.product_id else 0.0

    def _consumption_lines(self, start, end):
        return self.env['stock.move.line'].search([
            ('product_id', '=', self.product_id.id),
            ('state', '=', 'done'),
            ('date', '>=', start),
            ('date', '<=', end),
            ('lot_id', '!=', False),
            ('location_id.usage', '=', 'internal'),
            ('location_dest_id.usage', '=', 'production'),
            ('move_id.l10n_ua_processing_id', '=', False),
            ('company_id', '=', self.company_id.id),
        ])

    def action_compute(self):
        self.ensure_one()
        self.line_ids.unlink()
        start = datetime.combine(self.date_from, time.min)
        end = datetime.combine(self.date_to, time.max)
        product = self.product_id
        data = {}

        def row(year):
            return data.setdefault(year, {
                'consumed_qty': 0.0, 'consumed_value': 0.0,
                'stock_qty': 0.0, 'stock_value': 0.0, 'lot_ids': set(),
            })

        unit_costs = {}
        for ml in self._consumption_lines(start, end):
            # One move takes several lots of a mixed silo: each line at the
            # average cost of its own lot just before the move.
            key = (ml.lot_id, ml.move_id.date)
            if key not in unit_costs:
                unit_costs[key] = product._run_avco(
                    at_date=ml.move_id.date - timedelta(seconds=1), lot=ml.lot_id)[0]
            vals = row(ml.lot_id.l10n_ua_harvest_year)
            vals['consumed_qty'] += ml.quantity_product_uom
            vals['consumed_value'] += ml.quantity_product_uom * unit_costs[key]
            vals['lot_ids'].add(ml.lot_id.id)

        lots = self.env['stock.move.line'].search([
            ('product_id', '=', product.id), ('state', '=', 'done'),
            ('date', '<=', end), ('lot_id', '!=', False),
            ('company_id', '=', self.company_id.id),
        ]).lot_id
        for lot in lots:
            qty = product.with_context(to_date=end, lot_id=lot.id).qty_available
            if product.uom_id.compare(qty, 0) <= 0:
                continue
            vals = row(lot.l10n_ua_harvest_year)
            vals['stock_qty'] += qty
            vals['stock_value'] += product._run_avco(at_date=end, lot=lot)[1]
            vals['lot_ids'].add(lot.id)

        lines = []
        for year in sorted(data):
            vals = data[year]
            lines.append({
                'report_id': self.id,
                'harvest_year': year,
                'consumed_qty': vals['consumed_qty'],
                'consumed_value': vals['consumed_value'],
                'stock_qty': vals['stock_qty'],
                'stock_value': vals['stock_value'],
                'lot_ids': [(6, 0, list(vals['lot_ids']))],
            })
        self.env['l10n_ua.harvest.year.report.line'].create(lines)
        # Stay on the same form: reopening it as a new action would stack a breadcrumb
        return False


class HarvestYearReportLine(models.TransientModel):
    _name = 'l10n_ua.harvest.year.report.line'
    _description = 'Економіка урожаю'
    _order = 'harvest_year'

    report_id = fields.Many2one('l10n_ua.harvest.year.report', required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='report_id.currency_id')
    harvest_year = fields.Integer(string='Урожай')
    consumed_qty = fields.Float(string='Списано у виробництво, т', digits=(16, 3))
    consumed_value = fields.Monetary(string='Вартість списаного')
    consumed_cost = fields.Monetary(string='Собівартість 1 т списаного', compute='_compute_derived')
    consumed_market_value = fields.Monetary(string='Списане за ринком', compute='_compute_derived')
    consumed_effect = fields.Monetary(
        string='Ефект урожаю у собівартості', compute='_compute_derived',
        help='Ринкова вартість списаного мінус облікова: на скільки собівартість продукції '
             'нижча (плюс) або вища (мінус), ніж якби зерно оцінювалося за ринком.')
    stock_qty = fields.Float(string='Залишок, т', digits=(16, 3))
    stock_value = fields.Monetary(string='Вартість залишку')
    stock_cost = fields.Monetary(string='Вартість 1 т залишку', compute='_compute_derived')
    stock_market_value = fields.Monetary(string='Залишок за ринком', compute='_compute_derived')
    stock_effect = fields.Monetary(string='Різниця з ринком (залишок)', compute='_compute_derived')
    lot_ids = fields.Many2many('stock.lot', string='Партії')

    @api.depends('consumed_qty', 'consumed_value', 'stock_qty', 'stock_value', 'report_id.market_price')
    def _compute_derived(self):
        for line in self:
            price = line.report_id.market_price
            line.consumed_cost = line.consumed_value / line.consumed_qty if line.consumed_qty else 0.0
            line.consumed_market_value = line.consumed_qty * price
            line.consumed_effect = line.consumed_market_value - line.consumed_value
            line.stock_cost = line.stock_value / line.stock_qty if line.stock_qty else 0.0
            line.stock_market_value = line.stock_qty * price
            line.stock_effect = line.stock_market_value - line.stock_value

    def action_open_lots(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Партії урожаю %s', self.harvest_year),
            'res_model': 'stock.lot',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.lot_ids.ids)],
        }
