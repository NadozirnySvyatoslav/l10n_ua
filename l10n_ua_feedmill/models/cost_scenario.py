from odoo import api, fields, models
from odoo.exceptions import UserError

MARGIN_BASES = [
    ('price', 'Маржа від ціни продажу'),
    ('cost', 'Націнка на собівартість'),
]


def price_for_margin(cost, margin_pct, base):
    """Selling price giving the target margin on the given cost."""
    margin = (margin_pct or 0.0) / 100.0
    if base == 'cost':
        return cost * (1 + margin)
    return cost / (1 - margin) if margin < 1 else 0.0


def margin_pct(price, cost, base):
    if base == 'cost':
        return 100.0 * (price - cost) / cost if cost else 0.0
    return 100.0 * (price - cost) / price if price else 0.0


class CostScenario(models.Model):
    """What-if model on top of a cost plan: change plant expenses and raw
    material prices by percent and see the effect on the cost of 1 t, the
    margin, the selling price and the profit of every product. Scenarios do
    not touch accounting; a chosen one can become a new plan."""
    _name = 'l10n_ua.cost.scenario'
    _description = 'Сценарій собівартості'
    _inherit = ['mail.thread']
    _order = 'plan_id desc, sequence, id'
    _check_company_auto = True

    name = fields.Char(string='Сценарій', required=True, tracking=True)
    sequence = fields.Integer(default=10)
    plan_id = fields.Many2one(
        'l10n_ua.cost.plan', string='Базовий план', required=True,
        domain="[('company_id', '=', company_id)]")
    company_id = fields.Many2one(
        'res.company', string='Компанія', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    user_id = fields.Many2one('res.users', string='Автор', default=lambda self: self.env.user)
    target_margin = fields.Float(string='Цільова маржа, %', digits=(5, 2), default=20.0)
    margin_base = fields.Selection(MARGIN_BASES, string='База маржі', required=True, default='price')
    change_ids = fields.One2many('l10n_ua.cost.scenario.change', 'scenario_id', string='Зміни', copy=True)
    result_ids = fields.One2many('l10n_ua.cost.scenario.result', 'scenario_id', string='Результат')
    new_plan_id = fields.Many2one('l10n_ua.cost.plan', string='Новий план', readonly=True, copy=False)
    state = fields.Selection(
        [('draft', 'Чернетка'), ('computed', 'Розраховано'), ('applied', 'Став планом')],
        string='Статус', default='draft', required=True, tracking=True, copy=False)
    total_cost_diff = fields.Monetary(string='Зміна собівартості обсягу', compute='_compute_totals')
    total_profit_diff = fields.Monetary(string='Зміна прибутку', compute='_compute_totals')
    note = fields.Text(string='Опис')

    @api.depends('result_ids.cost_diff_amount', 'result_ids.profit_diff')
    def _compute_totals(self):
        for rec in self:
            rec.total_cost_diff = sum(rec.result_ids.mapped('cost_diff_amount'))
            rec.total_profit_diff = sum(rec.result_ids.mapped('profit_diff'))

    def _changes(self):
        """({component: new price}, {plan item: factor}) of the scenario."""
        self.ensure_one()
        price_map = self.plan_id._price_map()
        prices = {}
        factors = {}
        for change in self.change_ids:
            factor = 1.0 + change.percent / 100.0
            if change.change_type == 'material' and change.product_id:
                base = prices.get(change.product_id, price_map.get(change.product_id, change.product_id.standard_price))
                prices[change.product_id] = base * factor
            elif change.change_type == 'item' and change.item_id:
                factors[change.item_id] = factors.get(change.item_id, 1.0) * factor
        return prices, factors

    def action_compute(self):
        for rec in self:
            plan = rec.plan_id
            base = plan._compute_costs()
            prices, factors = rec._changes()
            scenario = plan._compute_costs(prices=prices, item_factor=factors)
            rec.result_ids.unlink()
            vals = []
            for line in plan.product_line_ids:
                sale_price = line.product_id._l10n_ua_sale_price()
                vals.append({
                    'scenario_id': rec.id,
                    'product_id': line.product_id.id,
                    'planned_qty': line.planned_qty,
                    'base_unit': base[line]['total'],
                    'scenario_unit': scenario[line]['total'],
                    'sale_price': sale_price,
                })
            self.env['l10n_ua.cost.scenario.result'].create(vals)
            rec.state = 'computed'
        return True

    def action_apply_as_plan(self):
        """Copy the base plan with the scenario changes as a new draft plan."""
        self.ensure_one()
        if self.state == 'draft':
            self.action_compute()
        prices, factors = self._changes()
        plan = self.plan_id
        new_plan = plan.copy({
            'name': '%s — %s' % (plan.name, self.name),
            'scenario_id': self.id,
            'state': 'draft',
        })
        for price in new_plan.price_ids:
            if price.product_id in prices:
                price.plan_price = prices[price.product_id]
        for old_item, new_item in zip(plan.item_ids, new_plan.item_ids):
            if old_item in factors:
                new_item.plan_amount = old_item.plan_amount * factors[old_item]
            new_item.actual_amount = 0.0
        self.write({'new_plan_id': new_plan.id, 'state': 'applied'})
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'l10n_ua.cost.plan',
            'res_id': new_plan.id,
            'view_mode': 'form',
        }

    def action_compare(self):
        plans = self.plan_id
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Порівняння сценаріїв'),
            'res_model': 'l10n_ua.cost.scenario.result',
            'view_mode': 'pivot,list,graph',
            'domain': [('scenario_id.plan_id', 'in', plans.ids)],
            'context': {'pivot_measures': ['scenario_unit', 'scenario_margin', 'profit_diff']},
        }


class CostScenarioChange(models.Model):
    _name = 'l10n_ua.cost.scenario.change'
    _description = 'Сценарій: зміна'

    scenario_id = fields.Many2one('l10n_ua.cost.scenario', required=True, ondelete='cascade', index=True)
    plan_id = fields.Many2one(related='scenario_id.plan_id')
    change_type = fields.Selection(
        [('item', 'Стаття витрат'), ('material', 'Ціна сировини')],
        string='Що змінюється', required=True, default='material')
    item_id = fields.Many2one(
        'l10n_ua.cost.plan.item', string='Стаття витрат', domain="[('plan_id', '=', plan_id)]")
    product_id = fields.Many2one(
        'product.product', string='Сировина', domain="[('id', 'in', parent.plan_component_ids)]")
    percent = fields.Float(string='Зміна, %', digits=(5, 2), required=True)


class CostScenarioResult(models.Model):
    _name = 'l10n_ua.cost.scenario.result'
    _description = 'Сценарій: результат по продукту'
    _order = 'scenario_id, id'

    scenario_id = fields.Many2one('l10n_ua.cost.scenario', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='scenario_id.company_id', store=True)
    currency_id = fields.Many2one(related='scenario_id.currency_id')
    product_id = fields.Many2one('product.product', string='Продукт', required=True)
    planned_qty = fields.Float(string='Обсяг, т', digits=(16, 3))
    base_unit = fields.Monetary(string='Собівартість 1 т: план')
    scenario_unit = fields.Monetary(string='Собівартість 1 т: сценарій')
    cost_diff = fields.Monetary(string='Різниця на 1 т', compute='_compute_derived', store=True)
    cost_diff_pct = fields.Float(string='Різниця, %', digits=(5, 2), compute='_compute_derived', store=True,
                                 aggregator='avg')
    cost_diff_amount = fields.Monetary(string='Різниця на обсяг', compute='_compute_derived', store=True)
    sale_price = fields.Monetary(string='Ціна продажу')
    base_margin = fields.Float(string='Маржа план, %', digits=(5, 2), compute='_compute_derived', store=True,
                               aggregator='avg')
    scenario_margin = fields.Float(string='Маржа сценарій, %', digits=(5, 2), compute='_compute_derived',
                                   store=True, aggregator='avg')
    base_profit = fields.Monetary(string='Прибуток план', compute='_compute_derived', store=True)
    scenario_profit = fields.Monetary(string='Прибуток сценарій', compute='_compute_derived', store=True)
    profit_diff = fields.Monetary(string='Зміна прибутку', compute='_compute_derived', store=True)
    recommended_price = fields.Monetary(
        string='Ціна для цільової маржі', compute='_compute_derived', store=True)
    price_change = fields.Monetary(string='Потрібна зміна ціни', compute='_compute_derived', store=True)

    @api.depends('base_unit', 'scenario_unit', 'sale_price', 'planned_qty',
                 'scenario_id.target_margin', 'scenario_id.margin_base')
    def _compute_derived(self):
        for res in self:
            base = res.scenario_id.margin_base or 'price'
            res.cost_diff = res.scenario_unit - res.base_unit
            res.cost_diff_pct = 100.0 * res.cost_diff / res.base_unit if res.base_unit else 0.0
            res.cost_diff_amount = res.cost_diff * res.planned_qty
            res.base_margin = margin_pct(res.sale_price, res.base_unit, base)
            res.scenario_margin = margin_pct(res.sale_price, res.scenario_unit, base)
            res.base_profit = (res.sale_price - res.base_unit) * res.planned_qty
            res.scenario_profit = (res.sale_price - res.scenario_unit) * res.planned_qty
            res.profit_diff = res.scenario_profit - res.base_profit
            res.recommended_price = price_for_margin(res.scenario_unit, res.scenario_id.target_margin, base)
            res.price_change = res.recommended_price - res.sale_price


class CostScenarioComponents(models.Model):
    _inherit = 'l10n_ua.cost.scenario'

    plan_component_ids = fields.Many2many(related='plan_id.component_ids')
