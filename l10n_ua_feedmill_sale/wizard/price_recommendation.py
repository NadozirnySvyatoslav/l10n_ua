from odoo import api, fields, models

from odoo.addons.l10n_ua_feedmill.models.cost_scenario import margin_pct, price_for_margin


class PriceRecommendation(models.TransientModel):
    """Price decision support: every kind of cost of each product next to the
    target margin and the current price of each customer group."""
    _name = 'l10n_ua.price.recommendation'
    _description = 'Рекомендовані ціни продажу'

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date = fields.Date(string='Дата', required=True, default=fields.Date.context_today)
    group_ids = fields.Many2many(
        'l10n_ua.customer.group', string='Групи клієнтів',
        default=lambda self: self.env['l10n_ua.customer.group'].search([('target_margin', '>', 0)]))
    product_ids = fields.Many2many(
        'product.product', string='Продукти',
        default=lambda self: self.env['product.product'].search([('l10n_ua_cost_plan_id', '!=', False)]))
    line_ids = fields.One2many('l10n_ua.price.recommendation.line', 'wizard_id', string='Ціни')
    below_count = fields.Integer(string='Нижче цільової маржі', compute='_compute_below_count')

    @api.depends('date')
    def _compute_display_name(self):
        for wiz in self:
            name = self.env._('Рекомендовані ціни')
            wiz.display_name = f'{name} на {wiz.date:%d.%m.%Y}' if wiz.date else name

    @api.depends('line_ids.below_target')
    def _compute_below_count(self):
        for wiz in self:
            wiz.below_count = len(wiz.line_ids.filtered('below_target'))

    def action_compute(self):
        self.ensure_one()
        self.line_ids.unlink()
        vals = []
        for product in self.product_ids:
            costs = product._l10n_ua_cost_types(self.date)
            for group in self.group_ids:
                vals.append({
                    'wizard_id': self.id,
                    'product_id': product.id,
                    'group_id': group.id,
                    'historical': costs['historical'],
                    'current': costs['current'],
                    'expected': costs['expected'],
                    'planned': costs['planned'],
                    'replacement': costs['replacement'],
                    'material_market': costs['material_market'],
                    'current_price': product._l10n_ua_sale_price(group),
                })
        self.env['l10n_ua.price.recommendation.line'].create(vals)
        # Stay on the same form: reopening it as a new action would stack a breadcrumb
        return False

    def action_apply(self):
        """Write the recommended prices of the selected (or all) lines into
        the pricelists of the groups as fixed prices."""
        self.ensure_one()
        lines = self.line_ids.filtered('selected') or self.line_ids
        for line in lines:
            pricelist = line.group_id.pricelist_id
            if not pricelist:
                continue
            item = pricelist.item_ids.filtered(
                lambda i: i.applied_on == '0_product_variant' and i.product_id == line.product_id)[:1]
            vals = {'compute_price': 'fixed', 'fixed_price': line.recommended_price}
            if item:
                item.write(vals)
            else:
                pricelist.item_ids = [(0, 0, dict(vals, applied_on='0_product_variant', product_id=line.product_id.id))]
        return self.action_compute()


class PriceRecommendationLine(models.TransientModel):
    _name = 'l10n_ua.price.recommendation.line'
    _description = 'Рекомендована ціна'
    _order = 'product_id, group_id'

    wizard_id = fields.Many2one('l10n_ua.price.recommendation', required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='wizard_id.currency_id')
    selected = fields.Boolean(string='Оновити')
    product_id = fields.Many2one('product.product', string='Продукт')
    group_id = fields.Many2one('l10n_ua.customer.group', string='Група клієнтів')
    historical = fields.Monetary(string='Історична фактична')
    current = fields.Monetary(string='Поточна')
    expected = fields.Monetary(string='Очікувана')
    planned = fields.Monetary(string='Планова виробнича')
    replacement = fields.Monetary(string='Вартість заміщення')
    material_market = fields.Monetary(string='Ринкова ціна основної сировини')
    target_margin = fields.Float(related='group_id.target_margin', string='Цільова маржа, %')
    margin_base = fields.Selection(related='group_id.margin_base')
    cost_basis = fields.Selection(related='group_id.cost_basis', string='Від собівартості')
    basis_cost = fields.Monetary(string='Собівартість для ціни', compute='_compute_derived')
    recommended_price = fields.Monetary(string='Рекомендована ціна', compute='_compute_derived')
    current_price = fields.Monetary(string='Поточна ціна')
    current_margin = fields.Float(string='Поточна маржа, %', digits=(5, 2), compute='_compute_derived')
    below_target = fields.Boolean(string='Нижче цільової', compute='_compute_derived')
    price_gap = fields.Monetary(string='Різниця з рекомендованою', compute='_compute_derived')

    @api.depends('historical', 'current', 'expected', 'planned', 'replacement', 'current_price',
                 'group_id.target_margin', 'group_id.margin_base', 'group_id.cost_basis')
    def _compute_derived(self):
        for line in self:
            basis = line.group_id.cost_basis or 'replacement'
            cost = line[basis]
            base = line.group_id.margin_base or 'price'
            line.basis_cost = cost
            line.recommended_price = price_for_margin(cost, line.group_id.target_margin, base)
            line.current_margin = margin_pct(line.current_price, cost, base)
            line.below_target = bool(line.group_id.target_margin) and \
                line.current_margin < line.group_id.target_margin - 0.005
            line.price_gap = line.recommended_price - line.current_price
