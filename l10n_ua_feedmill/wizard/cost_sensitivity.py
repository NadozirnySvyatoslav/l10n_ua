from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models.cost_scenario import MARGIN_BASES, margin_pct, price_for_margin


class CostSensitivity(models.TransientModel):
    """How the cost and the margin of each product react to the market
    price of the main raw material.

    * Expected cost — what accounting will show: the grain in stock goes to
      production at its batch cost; only the part of the plan need not
      covered by stock is bought at the market price.
    * Economic cost — every tonne of the raw material at the market price
      (what the same product would cost if all grain were bought today).
    """
    _name = 'l10n_ua.cost.sensitivity'
    _description = 'Чутливість собівартості до ринкової ціни сировини'

    plan_id = fields.Many2one('l10n_ua.cost.plan', string='План', required=True)
    company_id = fields.Many2one(related='plan_id.company_id')
    currency_id = fields.Many2one(related='plan_id.currency_id')
    material_id = fields.Many2one(
        'product.product', string='Сировина', required=True,
        compute='_compute_material_id', store=True, readonly=False, precompute=True)
    location_id = fields.Many2one(
        'stock.location', string='Звідки списується', domain="[('usage', '=', 'internal')]",
        help='Наприклад, змішаний силос; порожньо — усі склади.')
    prices = fields.Char(
        string='Ринкові ціни, грн/т', required=True, default='9000, 10000, 10500, 11000, 12000')
    current_market_price = fields.Monetary(
        string='Поточна ринкова ціна', compute='_compute_market_price', store=True, readonly=False)
    stock_qty = fields.Float(string='Залишок сировини, т', digits=(16, 3), compute='_compute_stock')
    stock_cost = fields.Monetary(string='Облікова вартість 1 т залишку', compute='_compute_stock')
    need_qty = fields.Float(string='Потреба за планом, т', digits=(16, 3), compute='_compute_stock')
    target_margin = fields.Float(string='Цільова маржа, %', digits=(5, 2), default=20.0)
    margin_base = fields.Selection(MARGIN_BASES, string='База маржі', required=True, default='price')
    line_ids = fields.One2many('l10n_ua.cost.sensitivity.line', 'wizard_id', string='Результат')

    @api.depends('plan_id', 'material_id')
    def _compute_display_name(self):
        for wiz in self:
            name = self.env._('Чутливість до ціни сировини')
            if wiz.plan_id:
                name = f'{name}: {wiz.plan_id.name}'
            wiz.display_name = name

    @api.depends('plan_id')
    def _compute_material_id(self):
        for wiz in self:
            wiz.material_id = wiz.plan_id.main_material_id

    @api.depends('material_id', 'location_id', 'plan_id')
    def _compute_stock(self):
        for wiz in self:
            material = wiz.material_id
            if not material or not wiz.plan_id:
                wiz.stock_qty = wiz.stock_cost = wiz.need_qty = 0.0
                continue
            domain = [('product_id', '=', material.id), ('quantity', '>', 0)]
            if wiz.location_id:
                domain.append(('location_id', 'child_of', wiz.location_id.id))
            else:
                domain.append(('location_id.usage', '=', 'internal'))
            quants = self.env['stock.quant'].search(domain)
            wiz.stock_qty = sum(quants.mapped('quantity'))
            wiz.stock_cost = material._l10n_ua_current_cost(wiz.location_id or None)
            need = 0.0
            for line in wiz.plan_id.product_line_ids:
                for comp, qty in wiz.plan_id._bom_components(line):
                    if comp == material:
                        need += qty * line.planned_qty
            wiz.need_qty = need

    @api.depends('material_id', 'plan_id')
    def _compute_market_price(self):
        for wiz in self:
            wiz.current_market_price = self.env['l10n_ua.market.price']._get_price(
                wiz.material_id, fields.Date.context_today(self), wiz.plan_id.company_id
            ) if wiz.material_id and wiz.plan_id else 0.0

    def _price_list(self):
        values = []
        for part in (self.prices or '').replace(';', ',').split(','):
            part = part.strip().replace(' ', '')
            if not part:
                continue
            try:
                values.append(float(part))
            except ValueError:
                raise UserError(self.env._('Ціни перелічіть через кому: %s', self.prices))
        if self.current_market_price and self.current_market_price not in values:
            values.append(self.current_market_price)
        return sorted(set(values))

    def _expected_price(self, market):
        need = self.need_qty
        if not need:
            return self.stock_cost or market
        from_stock = min(self.stock_qty, need)
        return (from_stock * self.stock_cost + (need - from_stock) * market) / need

    def action_compute(self):
        self.ensure_one()
        self.line_ids.unlink()
        plan = self.plan_id
        vals = []
        for market in self._price_list():
            expected = plan._compute_costs(prices={self.material_id: self._expected_price(market)})
            economic = plan._compute_costs(prices={self.material_id: market})
            for line in plan.product_line_ids:
                vals.append({
                    'wizard_id': self.id,
                    'market_price': market,
                    'is_current': market == self.current_market_price,
                    'product_id': line.product_id.id,
                    'expected_unit': expected[line]['total'],
                    'economic_unit': economic[line]['total'],
                    'sale_price': line.product_id._l10n_ua_sale_price(),
                })
        self.env['l10n_ua.cost.sensitivity.line'].create(vals)
        # Stay on the same form: reopening it as a new action would stack a breadcrumb
        return False


class CostSensitivityLine(models.TransientModel):
    _name = 'l10n_ua.cost.sensitivity.line'
    _description = 'Чутливість: рядок'
    _order = 'product_id, market_price'

    wizard_id = fields.Many2one('l10n_ua.cost.sensitivity', required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='wizard_id.currency_id')
    market_price = fields.Monetary(string='Ринкова ціна сировини')
    is_current = fields.Boolean(string='Поточна')
    product_id = fields.Many2one('product.product', string='Продукт')
    expected_unit = fields.Monetary(string='Очікувана собівартість 1 т')
    economic_unit = fields.Monetary(string='Економічна собівартість 1 т')
    sale_price = fields.Monetary(string='Поточна ціна продажу')
    expected_margin = fields.Float(string='Очікувана маржа, %', digits=(5, 2), compute='_compute_derived')
    economic_margin = fields.Float(string='Маржа за ринком, %', digits=(5, 2), compute='_compute_derived')
    recommended_price = fields.Monetary(
        string='Рекомендована ціна', compute='_compute_derived',
        help='Ціна, що дає цільову маржу на економічну собівартість (вартість заміщення сировини).')

    @api.depends('expected_unit', 'economic_unit', 'sale_price', 'wizard_id.target_margin', 'wizard_id.margin_base')
    def _compute_derived(self):
        for line in self:
            base = line.wizard_id.margin_base
            line.expected_margin = margin_pct(line.sale_price, line.expected_unit, base)
            line.economic_margin = margin_pct(line.sale_price, line.economic_unit, base)
            line.recommended_price = price_for_margin(line.economic_unit, line.wizard_id.target_margin, base)
