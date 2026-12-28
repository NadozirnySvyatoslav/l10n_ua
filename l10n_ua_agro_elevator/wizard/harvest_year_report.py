from datetime import datetime, time, timedelta

from odoo import api, fields, models

from .dashboard_tools import PALETTE, fmt, month_of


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
                            default=lambda self: self._default_period()[0])
    date_to = fields.Date(string='По', required=True, default=lambda self: self._default_period()[1])
    market_price = fields.Monetary(
        string='Ринкова ціна, грн/т', compute='_compute_market_price', store=True, readonly=False)
    line_ids = fields.One2many('l10n_ua.harvest.year.report.line', 'report_id', string='Урожаї')
    dashboard = fields.Html(string='Наочно', readonly=True, sanitize=False)

    @api.model
    def _last_consumption(self):
        """Last issue of grain to production: the report opens on its month."""
        return self.env['stock.move.line'].search([
            ('product_id.l10n_ua_is_grain', '=', True),
            ('lot_id.l10n_ua_harvest_year', '!=', 0),
            ('state', '=', 'done'),
            ('location_id.usage', '=', 'internal'),
            ('location_dest_id.usage', '=', 'production'),
            ('move_id.l10n_ua_processing_id', '=', False),
            ('company_id', '=', self.env.company.id),
        ], order='date desc, id desc', limit=1)

    @api.model
    def _default_period(self):
        today = fields.Date.context_today(self)
        last = self._last_consumption()
        return month_of(fields.Datetime.context_timestamp(self, last.date).date() if last else today, today)

    @api.model
    def action_open_latest(self):
        """Open the report already computed for the last month with data."""
        last = self._last_consumption()
        report = self
        if last:
            report = self.create({'product_id': last.product_id.id})
            report.action_compute()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Економіка урожаїв'),
            'res_model': self._name,
            'res_id': report.id,
            'view_mode': 'form',
            'target': 'current',
        }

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
                'stock_qty': 0.0, 'stock_value': 0.0, 'opening_qty': 0.0, 'lot_ids': set(),
            })

        unit_costs = {}
        consumption = []
        for ml in self._consumption_lines(start, end):
            # One move takes several lots of a mixed silo: each line at the
            # average cost of its own lot just before the move.
            key = (ml.lot_id, ml.move_id.date)
            if key not in unit_costs:
                unit_costs[key] = product._run_avco(
                    at_date=ml.move_id.date - timedelta(seconds=1), lot=ml.lot_id)[0]
            vals = row(ml.lot_id.l10n_ua_harvest_year)
            vals['consumed_qty'] += ml.quantity_product_uom
            value = ml.quantity_product_uom * unit_costs[key]
            vals['consumed_value'] += value
            consumption.append((ml, value))
            vals['lot_ids'].add(ml.lot_id.id)

        # Quantities come from the done moves of the lots: `qty_available` with
        # `to_date` rolls back later moves without looking at the lot.
        compare = product.uom_id.compare
        for lot, qty in self._lot_stock(start, strict=True).items():
            if compare(qty, 0) > 0:
                row(lot.l10n_ua_harvest_year)['opening_qty'] += qty
        for lot, qty in self._lot_stock(end).items():
            if compare(qty, 0) <= 0:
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
                'opening_qty': vals['opening_qty'],
                'consumed_qty': vals['consumed_qty'],
                'consumed_value': vals['consumed_value'],
                'stock_qty': vals['stock_qty'],
                'stock_value': vals['stock_value'],
                'lot_ids': [(6, 0, list(vals['lot_ids']))],
            })
        self.env['l10n_ua.harvest.year.report.line'].create(lines)
        self.dashboard = self.env['ir.qweb']._render(
            'l10n_ua_agro_elevator.harvest_dashboard', self._dashboard_values(end, consumption)) if lines else False
        # Stay on the same form: reopening it as a new action would stack a breadcrumb
        return False

    def _location_stock(self, date, strict=False):
        """{(location, lot): quantity} of the grain on the date, from done moves.
        `strict` leaves out the moves made exactly at that moment."""
        MoveLine = self.env['stock.move.line']
        domain = [
            ('product_id', '=', self.product_id.id), ('state', '=', 'done'),
            ('date', '<' if strict else '<=', date), ('lot_id', '!=', False),
            ('company_id', '=', self.company_id.id),
        ]
        stock = {}
        for field, sign in (('location_dest_id', 1), ('location_id', -1)):
            for location, lot, qty in MoveLine._read_group(
                    domain + [(f'{field}.usage', 'in', ('internal', 'transit'))],
                    [field, 'lot_id'], ['quantity_product_uom:sum']):
                stock[location, lot] = stock.get((location, lot), 0.0) + sign * qty
        return stock

    def _lot_stock(self, date, strict=False):
        result = {}
        for (_location, lot), qty in self._location_stock(date, strict=strict).items():
            result[lot] = result.get(lot, 0.0) + qty
        return result

    def _silo_stock(self, end):
        """{location: {harvest year: quantity}} on the end of the period."""
        compare = self.product_id.uom_id.compare
        result = {}
        for (location, lot), qty in self._location_stock(end).items():
            if compare(qty, 0) > 0:
                years = result.setdefault(location, {})
                years[lot.l10n_ua_harvest_year] = years.get(lot.l10n_ua_harvest_year, 0.0) + qty
        return result

    def _dashboard_values(self, end, consumption):
        """Values of the visual summary. `consumption`: [(move line, value)]."""
        self.ensure_one()
        lines = self.line_ids.sorted('harvest_year')
        colors = {line.harvest_year: PALETTE[i % len(PALETTE)] for i, line in enumerate(lines)}

        def parts(quantities):
            total = sum(quantities.values())
            return [{
                'year': year, 'qty': qty, 'color': colors.get(year, '#718096'),
                'pct': 100.0 * qty / total if total else 0.0,
            } for year, qty in sorted(quantities.items()) if qty]

        def stage(title, field):
            quantities = {line.harvest_year: line[field] for line in lines}
            return {'title': title, 'total': sum(quantities.values()), 'parts': parts(quantities)}

        silos = [{
            'name': location.name, 'total': sum(years.values()), 'mixed': len(years) > 1, 'parts': parts(years),
        } for location, years in sorted(
            self._silo_stock(end).items(), key=lambda item: item[0].complete_name or '')]
        consumed_qty = sum(lines.mapped('consumed_qty'))
        consumed_value = sum(lines.mapped('consumed_value'))
        return {
            'report': self,
            'fmt': fmt,
            'lines': lines,
            'colors': colors,
            'stages': [
                stage(self.env._('Залишок на початок'), 'opening_qty'),
                stage(self.env._('Надійшло (після доробки)'), 'received_qty'),
                stage(self.env._('Списано у виробництво'), 'consumed_qty'),
                stage(self.env._('Залишок на кінець'), 'stock_qty'),
            ],
            'silos': silos,
            'consumed_qty': consumed_qty,
            'average_cost': consumed_value / consumed_qty if consumed_qty else 0.0,
            'effect': sum(lines.mapped('consumed_effect')),
            'max_cost': max([self.market_price] + lines.mapped('consumed_cost')) or 1.0,
        }


class HarvestYearReportLine(models.TransientModel):
    _name = 'l10n_ua.harvest.year.report.line'
    _description = 'Економіка урожаю'
    _order = 'harvest_year'

    report_id = fields.Many2one('l10n_ua.harvest.year.report', required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='report_id.currency_id')
    harvest_year = fields.Integer(string='Урожай')
    opening_qty = fields.Float(string='Залишок на початок, т', digits=(16, 3))
    received_qty = fields.Float(
        string='Надійшло, т', digits=(16, 3), compute='_compute_received_qty',
        help='Приймання за період за вирахуванням відходів, усушки та інших вибуттів, '
             'крім списання у виробництво.')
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

    @api.depends('opening_qty', 'consumed_qty', 'stock_qty')
    def _compute_received_qty(self):
        for line in self:
            line.received_qty = line.stock_qty + line.consumed_qty - line.opening_qty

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
