from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

BASES = [
    ('quantity', 'Тонни виробленої продукції'),
    ('machine_hours', 'Машино-години'),
    ('material', 'Вартість сировини'),
    ('custom', 'Коефіцієнти продуктів'),
]


class CostPlan(models.Model):
    """Monthly plan of the feed mill: volumes by recipe, plant expenses by
    item, planned prices of raw materials and the base on which expenses
    are allocated to products. Gives the planned cost of 1 t of each product
    and the conversion rates applied to manufacturing orders."""
    _name = 'l10n_ua.cost.plan'
    _description = 'План собівартості'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_from desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Назва', required=True, tracking=True)
    company_id = fields.Many2one(
        'res.company', string='Компанія', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date_from = fields.Date(string='Період з', required=True, tracking=True)
    date_to = fields.Date(string='по', required=True, tracking=True)
    state = fields.Selection(
        [('draft', 'Чернетка'), ('approved', 'Затверджено'), ('closed', 'Закрито')],
        string='Статус', default='draft', required=True, tracking=True, copy=False)
    base = fields.Selection(
        BASES, string='База розподілу витрат', required=True, default='quantity', tracking=True,
        help='За якою базою витрати заводу розподіляються між продуктами. '
             'Базу можна змінити — планова собівартість перерахується.')
    elevator_shipment_rate = fields.Monetary(
        string='Відвантаження зерна у виробництво, грн/т',
        help='Тариф елеватора за передачу зерна в цех; додається до собівартості '
             'продукту пропорційно вмісту зерна в рецептурі.')
    main_material_id = fields.Many2one(
        'product.product', string='Основна сировина',
        help='Сировина, до ціни якої найчутливіша собівартість (для аналізу чутливості).')
    product_line_ids = fields.One2many('l10n_ua.cost.plan.product', 'plan_id', string='Продукти', copy=True)
    item_ids = fields.One2many('l10n_ua.cost.plan.item', 'plan_id', string='Статті витрат', copy=True)
    price_ids = fields.One2many('l10n_ua.cost.plan.price', 'plan_id', string='Ціни сировини', copy=True)
    scenario_id = fields.Many2one('l10n_ua.cost.scenario', string='Створено зі сценарію', copy=False, readonly=True)
    closing_ids = fields.One2many('l10n_ua.cost.closing', 'plan_id', string='Закриття')
    planned_qty = fields.Float(string='Обсяг, т', digits=(16, 3), compute='_compute_totals')
    expense_amount = fields.Monetary(string='Витрати заводу (цех)', compute='_compute_totals')
    elevator_expense_amount = fields.Monetary(string='Витрати елеватора', compute='_compute_totals')
    conversion_rate = fields.Monetary(string='Переробка, грн/т (сер.)', compute='_compute_totals')
    note = fields.Text(string='Примітка')

    @api.depends('product_line_ids.planned_qty', 'item_ids.plan_amount', 'item_ids.cost_center')
    def _compute_totals(self):
        for plan in self:
            plan.planned_qty = sum(plan.product_line_ids.mapped('planned_qty'))
            feed = plan.item_ids.filtered(lambda i: i.cost_center == 'feedmill')
            plan.expense_amount = sum(feed.mapped('plan_amount'))
            plan.elevator_expense_amount = sum(plan.item_ids.filtered(
                lambda i: i.cost_center == 'elevator').mapped('plan_amount'))
            plan.conversion_rate = plan.expense_amount / plan.planned_qty if plan.planned_qty else 0.0

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for plan in self:
            if plan.date_from > plan.date_to:
                raise ValidationError(self.env._('Початок періоду пізніше за кінець.'))

    # ------------------------------------------------------------------
    # Cost model (also used by scenarios with changed prices / amounts)
    # ------------------------------------------------------------------

    def _price_map(self):
        self.ensure_one()
        return {p.product_id: p.plan_price for p in self.price_ids}

    def _bom_components(self, line):
        """[(component, qty in component UoM per 1 unit of the product)]."""
        bom = line.bom_id
        if not bom:
            return []
        bom_qty = bom.product_uom_id._compute_quantity(bom.product_qty, line.product_id.uom_id, round=False) or 1.0
        # not rounded: a norm of 1.65 kg per tonne is 0.00 t with 2 digits
        result = []
        for bl in bom.bom_line_ids:
            qty = bl.product_uom_id._compute_quantity(bl.product_qty, bl.product_id.uom_id, round=False)
            result.append((bl.product_id, qty / bom_qty))
        return result

    def _compute_costs(self, prices=None, item_factor=None):
        """Planned cost per product line.

        :param prices: {component: price} overriding the plan prices
        :param item_factor: {plan item: factor} multiplying the plan amounts
        :return: {line: dict(material, elevator, conversion, fixed, variable, total, share)}
        """
        self.ensure_one()
        price_map = self._price_map()
        if prices:
            price_map.update(prices)
        item_factor = item_factor or {}
        lines = self.product_line_ids
        material = {}
        elevator = {}
        for line in lines:
            comps = self._bom_components(line)
            material[line] = sum(qty * price_map.get(comp, comp.standard_price) for comp, qty in comps)
            grain_qty = sum(qty for comp, qty in comps if comp.l10n_ua_is_grain)
            elevator[line] = grain_qty * self.elevator_shipment_rate
        base_values = {}
        for line in lines:
            if self.base == 'material':
                base_values[line] = line.planned_qty * material[line]
            elif self.base in ('machine_hours', 'custom'):
                base_values[line] = line.planned_qty * line.base_per_unit
            else:
                base_values[line] = line.planned_qty
        total_base = sum(base_values.values())
        feed_items = self.item_ids.filtered(lambda i: i.cost_center == 'feedmill')
        fixed = sum(i.plan_amount * item_factor.get(i, 1.0) for i in feed_items if i.behaviour == 'fixed')
        variable = sum(i.plan_amount * item_factor.get(i, 1.0) for i in feed_items if i.behaviour == 'variable')
        result = {}
        for line in lines:
            share = base_values[line] / total_base if total_base else 0.0
            qty = line.planned_qty
            fixed_unit = fixed * share / qty if qty else 0.0
            variable_unit = variable * share / qty if qty else 0.0
            result[line] = {
                'material': material[line],
                'elevator': elevator[line],
                'fixed': fixed_unit,
                'variable': variable_unit,
                'conversion': fixed_unit + variable_unit,
                'total': material[line] + elevator[line] + fixed_unit + variable_unit,
                'share': share,
            }
        return result

    def _line_for(self, product):
        self.ensure_one()
        return self.product_line_ids.filtered(lambda l: l.product_id == product)[:1]

    @api.model
    def _find_plan(self, product, date, company=None):
        company = company or self.env.company
        return self.search([
            ('company_id', '=', company.id),
            ('state', 'in', ('approved', 'closed')),
            ('date_from', '<=', date),
            ('date_to', '>=', date),
            ('product_line_ids.product_id', '=', product.id),
        ], limit=1)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_fill_prices(self):
        """Planned prices of all recipe components: current average cost
        (for lot-valued grain — the average of the batches in stock)."""
        MarketPrice = self.env['l10n_ua.market.price']
        for plan in self:
            existing = plan.price_ids.product_id
            components = self.env['product.product']
            for line in plan.product_line_ids:
                components |= line.bom_id.bom_line_ids.product_id
            vals = []
            for comp in components - existing:
                vals.append({
                    'plan_id': plan.id,
                    'product_id': comp.id,
                    'plan_price': comp._l10n_ua_current_cost(),
                })
            self.env['l10n_ua.cost.plan.price'].create(vals)
            for price in plan.price_ids:
                price.market_price = MarketPrice._get_price(price.product_id, plan.date_from, plan.company_id)
        return True

    def action_approve(self):
        for plan in self:
            if not plan.product_line_ids:
                raise UserError(self.env._('Додайте продукти з рецептурами та плановими обсягами.'))
            overlap = self.search([
                ('id', '!=', plan.id), ('company_id', '=', plan.company_id.id),
                ('state', '=', 'approved'),
                ('date_from', '<=', plan.date_to), ('date_to', '>=', plan.date_from),
                ('product_line_ids.product_id', 'in', plan.product_line_ids.product_id.ids),
            ])
            if overlap:
                raise UserError(self.env._(
                    'На цей період уже затверджено план %s. Поверніть його в чернетку.',
                    ', '.join(overlap.mapped('name'))))
            plan.state = 'approved'
            plan._apply_to_products()
        return True

    def _apply_to_products(self):
        self.ensure_one()
        costs = self._compute_costs()
        for line, cost in costs.items():
            line.product_id.product_tmpl_id.write({
                'l10n_ua_cost_plan_id': self.id,
                'l10n_ua_planned_material_cost': cost['material'],
                'l10n_ua_planned_elevator_cost': cost['elevator'],
                'l10n_ua_planned_conversion_cost': cost['conversion'],
                'l10n_ua_planned_cost': cost['total'],
            })

    def action_draft(self):
        for plan in self:
            if plan.closing_ids.filtered(lambda c: c.state == 'posted'):
                raise UserError(self.env._('За планом уже проведено закриття місяця.'))
        self.write({'state': 'draft'})


class CostPlanProduct(models.Model):
    _name = 'l10n_ua.cost.plan.product'
    _description = 'План собівартості: продукт'
    _order = 'plan_id, sequence, id'

    plan_id = fields.Many2one('l10n_ua.cost.plan', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='plan_id.company_id', store=True)
    currency_id = fields.Many2one(related='plan_id.currency_id')
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one('product.product', string='Продукт', required=True)
    bom_id = fields.Many2one(
        'mrp.bom', string='Рецептура', required=True,
        domain="['|', ('product_id', '=', product_id), '&', ('product_id', '=', False), ('product_tmpl_id.product_variant_ids', '=', product_id)]")
    planned_qty = fields.Float(string='Плановий обсяг, т', digits=(16, 3), required=True)
    base_per_unit = fields.Float(
        string='База на 1 т', digits=(16, 4), default=1.0,
        help='Машино-години на 1 т або коефіцієнт продукту — для відповідної бази розподілу.')
    material_unit = fields.Monetary(string='Сировина, грн/т', compute='_compute_costs')
    elevator_unit = fields.Monetary(string='Елеватор, грн/т', compute='_compute_costs')
    conversion_unit = fields.Monetary(string='Переробка, грн/т', compute='_compute_costs')
    fixed_unit = fields.Monetary(string='у т.ч. постійні, грн/т', compute='_compute_costs')
    total_unit = fields.Monetary(string='Собівартість 1 т', compute='_compute_costs')
    total_amount = fields.Monetary(string='Собівартість обсягу', compute='_compute_costs')
    share = fields.Float(string='Частка витрат, %', digits=(5, 2), compute='_compute_costs')

    @api.depends('planned_qty', 'base_per_unit', 'bom_id', 'plan_id.base',
                 'plan_id.elevator_shipment_rate', 'plan_id.item_ids.plan_amount',
                 'plan_id.item_ids.behaviour', 'plan_id.item_ids.cost_center',
                 'plan_id.price_ids.plan_price', 'plan_id.product_line_ids.planned_qty')
    def _compute_costs(self):
        for plan in self.plan_id:
            costs = plan._compute_costs()
            for line in self.filtered(lambda l: l.plan_id == plan):
                cost = costs.get(line) or {}
                line.material_unit = cost.get('material', 0.0)
                line.elevator_unit = cost.get('elevator', 0.0)
                line.conversion_unit = cost.get('conversion', 0.0)
                line.fixed_unit = cost.get('fixed', 0.0)
                line.total_unit = cost.get('total', 0.0)
                line.total_amount = line.total_unit * line.planned_qty
                line.share = 100.0 * cost.get('share', 0.0)
        for line in self.filtered(lambda l: not l.plan_id):
            line.material_unit = line.elevator_unit = line.conversion_unit = 0.0
            line.fixed_unit = line.total_unit = line.total_amount = line.share = 0.0

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if self.product_id and not self.bom_id:
            self.bom_id = self.env['mrp.bom']._bom_find(self.product_id)[self.product_id]


class CostPlanItem(models.Model):
    _name = 'l10n_ua.cost.plan.item'
    _description = 'План собівартості: стаття витрат'
    _order = 'plan_id, sequence, id'

    plan_id = fields.Many2one('l10n_ua.cost.plan', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='plan_id.company_id', store=True)
    currency_id = fields.Many2one(related='plan_id.currency_id')
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Стаття витрат', required=True)
    cost_center = fields.Selection(
        [('feedmill', 'Комбікормовий цех'), ('elevator', 'Елеватор')],
        string='Центр витрат', required=True, default='feedmill',
        help='Витрати елеватора відшкодовуються тарифами у вартості зерна і не '
             'розподіляються на комбікорм напряму.')
    behaviour = fields.Selection(
        [('fixed', 'Постійні'), ('variable', 'Змінні')],
        string='Поведінка', required=True, default='fixed',
        help='Змінні — пропорційні обсягу; постійні — не залежать від обсягу, '
             'тому недовиробництво підвищує їх на 1 т.')
    plan_amount = fields.Monetary(string='План на місяць')
    account_ids = fields.Many2many(
        'account.account', string='Рахунки обліку',
        help='З оборотів цих рахунків за період береться факт при закритті місяця.')
    actual_amount = fields.Monetary(string='Факт після закриття')
    variance = fields.Monetary(string='Відхилення', compute='_compute_variance')
    variance_pct = fields.Float(string='Відхилення, %', digits=(5, 1), compute='_compute_variance')

    @api.depends('plan_amount', 'actual_amount')
    def _compute_variance(self):
        for item in self:
            item.variance = item.actual_amount - item.plan_amount if item.actual_amount else 0.0
            item.variance_pct = 100.0 * item.variance / item.plan_amount if item.plan_amount and item.actual_amount else 0.0


class CostPlanPrice(models.Model):
    _name = 'l10n_ua.cost.plan.price'
    _description = 'План собівартості: ціна сировини'
    _order = 'plan_id, product_id'

    plan_id = fields.Many2one('l10n_ua.cost.plan', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='plan_id.company_id', store=True)
    currency_id = fields.Many2one(related='plan_id.currency_id')
    product_id = fields.Many2one('product.product', string='Сировина', required=True)
    uom_id = fields.Many2one(related='product_id.uom_id', string='Од.')
    plan_price = fields.Monetary(string='Планова ціна')
    current_cost = fields.Monetary(string='Поточна облікова вартість', compute='_compute_current_cost')
    market_price = fields.Monetary(string='Ринкова ціна')

    _product_uniq = models.Constraint('unique(plan_id, product_id)', 'Сировина вже є в плані.')

    @api.depends('product_id')
    def _compute_current_cost(self):
        for price in self:
            price.current_cost = price.product_id._l10n_ua_current_cost() if price.product_id else 0.0


class CostPlanComponents(models.Model):
    _inherit = 'l10n_ua.cost.plan'

    component_ids = fields.Many2many(
        'product.product', string='Сировина плану', compute='_compute_component_ids')

    @api.depends('price_ids.product_id', 'product_line_ids.bom_id')
    def _compute_component_ids(self):
        for plan in self:
            plan.component_ids = plan.price_ids.product_id | plan.product_line_ids.bom_id.bom_line_ids.product_id
