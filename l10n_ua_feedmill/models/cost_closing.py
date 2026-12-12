from datetime import datetime, time

from odoo import api, fields, models
from odoo.exceptions import UserError


class CostClosing(models.Model):
    """Month-end closing of the feed mill.

    Before closing, finished batches carry actual raw materials plus the
    planned conversion and elevator rates. The closing takes the actual
    expenses (from accounts or entered), the actual output and consumption,
    computes the actual cost of 1 t of each product, explains the variance
    from the plan (raw material price, consumption norm, conversion
    spending, production volume) and spreads the conversion variance between
    the batches still in stock (revalued) and those already sold.
    """
    _name = 'l10n_ua.cost.closing'
    _description = 'Закриття місяця: фактична собівартість'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_to desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Назва', required=True, default=lambda self: self.env._('Закриття місяця'))
    plan_id = fields.Many2one(
        'l10n_ua.cost.plan', string='План', required=True,
        domain="[('state', 'in', ('approved', 'closed')), ('company_id', '=', company_id)]")
    company_id = fields.Many2one(
        'res.company', string='Компанія', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date_from = fields.Date(related='plan_id.date_from', store=True)
    date_to = fields.Date(related='plan_id.date_to', store=True)
    state = fields.Selection(
        [('draft', 'Чернетка'), ('computed', 'Розраховано'), ('posted', 'Проведено')],
        string='Статус', default='draft', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('l10n_ua.cost.closing.line', 'closing_id', string='Продукти')
    item_ids = fields.One2many(related='plan_id.item_ids', string='Статті витрат', readonly=False)
    planned_qty = fields.Float(string='Плановий обсяг, т', digits=(16, 3), compute='_compute_totals')
    actual_qty = fields.Float(string='Фактичний обсяг, т', digits=(16, 3), compute='_compute_totals')
    expense_plan = fields.Monetary(string='Витрати цеху: план', compute='_compute_totals')
    expense_actual = fields.Monetary(string='Витрати цеху: факт', compute='_compute_totals')
    plan_rate = fields.Monetary(string='Переробка план, грн/т', compute='_compute_totals')
    actual_rate = fields.Monetary(string='Переробка факт, грн/т', compute='_compute_totals')
    elevator_actual = fields.Monetary(string='Витрати елеватора: факт', compute='_compute_totals')
    elevator_recovered = fields.Monetary(
        string='Елеватор: відшкодовано тарифами', compute='_compute_totals',
        help='Витрати елеватора, включені у вартість партій зерна (приймання, доробка, '
             'зберігання) і в собівартість продукції (відвантаження у виробництво).')
    elevator_result = fields.Monetary(string='Елеватор: результат', compute='_compute_totals')
    variance_total = fields.Monetary(string='Різниця план/факт', compute='_compute_totals')
    variance_stock = fields.Monetary(string='на залишок', compute='_compute_totals')
    variance_sold = fields.Monetary(string='на продане', compute='_compute_totals')
    journal_id = fields.Many2one(
        'account.journal', string='Журнал', domain="[('type', '=', 'general'), ('company_id', '=', company_id)]",
        default=lambda self: self._default_journal(),
        help='Журнал проводки закриття. Порожньо — закриття лише переоцінює партії, без проводки.')
    variance_account_id = fields.Many2one(
        'account.account', string='Рахунок виробництва',
        default=lambda self: self._default_wip_account(),
        help='Рахунок 23 «Виробництво»: на нього закриваються рахунки статей витрат, з нього '
             'списується різниця план/факт на запас і на собівартість реалізації.')
    close_expense_accounts = fields.Boolean(
        string='Закрити рахунки статей на 23', compute='_compute_close_expense_accounts',
        store=True, readonly=False,
        help='Фактичні витрати статей (обороти їх рахунків, напр. 91) переносяться на рахунок '
             'виробництва, а недовідшкодовані тарифами витрати елеватора — на собівартість '
             'реалізації. Потрібно, коли запаси обліковуються безперервно: тоді рух партій уже '
             'проведено через 23, і після закриття рахунок 23 обнуляється.')
    move_id = fields.Many2one('account.move', string='Проводка', readonly=True, copy=False)
    note = fields.Html(
        string='Порядок закриття', default=lambda self: self._default_note())

    @api.model
    def _default_journal(self):
        return self.env['account.journal'].search([
            *self.env['account.journal']._check_company_domain(self.env.company),
            ('type', '=', 'general'),
        ], limit=1)

    @api.model
    def _default_wip_account(self):
        Account = self.env['account.account']
        domain = Account._check_company_domain(self.env.company)
        return Account.search(domain + [('code', '=like', '231%')], order='code', limit=1) \
            or Account.search(domain + [('code', '=like', '23%')], order='code', limit=1)

    @api.depends('plan_id')
    def _compute_close_expense_accounts(self):
        for rec in self:
            rec.close_expense_accounts = any(
                p.valuation == 'real_time' for p in rec.plan_id.product_line_ids.product_id)

    @api.model
    def _default_note(self):
        return self.env._(
            '<p><b>Автоматично:</b> факт витрат з оборотів рахунків статей, обсяг і споживання з '
            'виробничих замовлень, розподіл витрат за базою, відхилення за причинами, переоцінка '
            'залишку партій, розподіл різниці на продане.</p>'
            '<p><b>Вручну:</b> провести первинні документи місяця (виробництво, нарахування зарплати, '
            'амортизацію, рахунки за енергію), перевірити факт статей, натиснути «Розрахувати» і '
            '«Провести».</p>')

    @api.depends('line_ids.planned_qty', 'line_ids.actual_qty', 'line_ids.actual_conversion',
                 'line_ids.variance_stock', 'line_ids.variance_sold', 'item_ids.actual_amount',
                 'item_ids.plan_amount')
    def _compute_totals(self):
        for rec in self:
            rec.planned_qty = sum(rec.line_ids.mapped('planned_qty'))
            rec.actual_qty = sum(rec.line_ids.mapped('actual_qty'))
            feed = rec.plan_id.item_ids.filtered(lambda i: i.cost_center == 'feedmill')
            rec.expense_plan = sum(feed.mapped('plan_amount'))
            rec.expense_actual = sum(feed.mapped('actual_amount'))
            rec.plan_rate = rec.expense_plan / rec.planned_qty if rec.planned_qty else 0.0
            rec.actual_rate = rec.expense_actual / rec.actual_qty if rec.actual_qty else 0.0
            elevator_items = rec.plan_id.item_ids.filtered(lambda i: i.cost_center == 'elevator')
            rec.elevator_actual = sum(elevator_items.mapped('actual_amount'))
            recovered = 0.0
            if rec.date_from and rec.date_to:
                recovered = sum(self.env['l10n_ua.elevator.cost'].search([
                    ('company_id', '=', rec.company_id.id),
                    ('date', '>=', rec.date_from), ('date', '<=', rec.date_to),
                ]).mapped('amount'))
            recovered += sum(rec.line_ids.mapped('elevator_applied'))
            rec.elevator_recovered = recovered
            rec.elevator_result = recovered - rec.elevator_actual
            rec.variance_stock = sum(rec.line_ids.mapped('variance_stock'))
            rec.variance_sold = sum(rec.line_ids.mapped('variance_sold'))
            rec.variance_total = rec.variance_stock + rec.variance_sold

    def _period_bounds(self):
        self.ensure_one()
        return datetime.combine(self.date_from, time.min), datetime.combine(self.date_to, time.max)

    def _productions(self):
        self.ensure_one()
        start, end = self._period_bounds()
        return self.env['mrp.production'].search([
            ('company_id', '=', self.company_id.id),
            ('state', '=', 'done'),
            ('date_finished', '>=', start),
            ('date_finished', '<=', end),
            ('product_id', 'in', self.plan_id.product_line_ids.product_id.ids),
        ])

    def action_fetch_actual(self):
        """Actual amount of each plan item = turnover of its accounts in the
        period (debit − credit of posted entries)."""
        for rec in self:
            for item in rec.plan_id.item_ids.filtered('account_ids'):
                groups = self.env['account.move.line']._read_group([
                    ('account_id', 'in', item.account_ids.ids),
                    ('parent_state', '=', 'posted'),
                    ('date', '>=', rec.date_from),
                    ('date', '<=', rec.date_to),
                    ('company_id', '=', rec.company_id.id),
                ], aggregates=['balance:sum'])
                item.actual_amount = groups[0][0] if groups else 0.0
        return True

    def action_compute(self):
        for rec in self:
            if rec.state == 'posted':
                continue
            if rec.plan_id.item_ids.filtered('account_ids'):
                rec.action_fetch_actual()
            rec._compute_lines()
            rec.state = 'computed'
        return True

    def _compute_lines(self):
        self.ensure_one()
        plan = self.plan_id
        self.line_ids.unlink()
        productions = self._productions()
        plan_costs = plan._compute_costs()
        start, end = self._period_bounds()

        # Actual conversion expenses of the mill, allocated on the actual base.
        feed_items = plan.item_ids.filtered(lambda i: i.cost_center == 'feedmill')
        actual_total = sum(feed_items.mapped('actual_amount'))
        actual_base = {}
        actual_qty = {}
        for line in plan.product_line_ids:
            mos = productions.filtered(lambda p: p.product_id == line.product_id)
            qty = sum(mo._l10n_ua_produced_qty() for mo in mos)
            actual_qty[line] = qty
            if plan.base == 'material':
                actual_base[line] = sum(mos.mapped('l10n_ua_material_actual'))
            elif plan.base in ('machine_hours', 'custom'):
                actual_base[line] = qty * line.base_per_unit
            else:
                actual_base[line] = qty
        total_base = sum(actual_base.values())

        vals_list = []
        for line in plan.product_line_ids:
            cost = plan_costs[line]
            mos = productions.filtered(lambda p: p.product_id == line.product_id)
            qty = actual_qty[line]
            raw = mos.move_raw_ids.filtered(lambda m: m.state == 'done')
            material_actual = sum(raw.mapped('value'))
            price_variance = sum(raw.mapped('l10n_ua_price_variance'))
            usage_variance = sum(raw.mapped('l10n_ua_usage_variance'))
            material_standard = material_actual - price_variance - usage_variance
            conversion_applied = sum(mo.l10n_ua_conversion_rate * mo._l10n_ua_produced_qty() for mo in mos)
            elevator_applied = sum(mo.l10n_ua_elevator_rate * mo._l10n_ua_produced_qty() for mo in mos)
            actual_conversion = actual_total * actual_base[line] / total_base if total_base else 0.0
            ratio = qty / line.planned_qty if line.planned_qty else 0.0
            fixed_plan = cost['fixed'] * line.planned_qty
            variable_plan = cost['variable'] * line.planned_qty
            flexed = fixed_plan + variable_plan * ratio
            volume_variance = fixed_plan * (1 - ratio)
            spending_variance = actual_conversion - flexed
            variance = actual_conversion - conversion_applied
            # Batches of the period still in stock at the end of the period.
            lots = mos.lot_producing_ids
            stock_qty = 0.0
            for lot in lots:
                stock_qty += lot.product_id.with_context(to_date=end, lot_id=lot.id).qty_available
            stock_qty = min(stock_qty, qty)
            variance_stock = variance * stock_qty / qty if qty else 0.0
            vals_list.append({
                'closing_id': self.id,
                'product_id': line.product_id.id,
                'planned_qty': line.planned_qty,
                'actual_qty': qty,
                'plan_unit': cost['total'],
                'material_standard': material_standard,
                'material_actual': material_actual,
                'price_variance': price_variance,
                'usage_variance': usage_variance,
                'conversion_plan': cost['conversion'] * line.planned_qty,
                'conversion_applied': conversion_applied,
                'elevator_applied': elevator_applied,
                'actual_conversion': actual_conversion,
                'spending_variance': spending_variance,
                'volume_variance': volume_variance,
                'stock_qty': stock_qty,
                'variance_stock': variance_stock,
                'variance_sold': variance - variance_stock,
                'production_ids': [(6, 0, mos.ids)],
            })
        self.env['l10n_ua.cost.closing.line'].create(vals_list)

    def action_post(self):
        for rec in self:
            if rec.state == 'draft':
                rec.action_compute()
            if rec.state != 'computed':
                continue
            rec._revalue_stock()
            rec._post_entry()
            rec.state = 'posted'
            rec.plan_id.state = 'closed'
        return True

    def _revalue_stock(self):
        """Raise (or lower) the cost of the batches of the period still in
        stock by the conversion variance per tonne."""
        self.ensure_one()
        _start, end = self._period_bounds()
        ProductValue = self.env['product.value'].sudo()
        for line in self.line_ids:
            if self.currency_id.is_zero(line.variance_unit):
                continue
            for lot in line.production_ids.lot_producing_ids:
                product = lot.product_id
                qty = product.with_context(to_date=end, lot_id=lot.id).qty_available
                if product.uom_id.compare(qty, 0) <= 0 or not product.lot_valuated:
                    continue
                value = product._run_avco(at_date=end, lot=lot)[1]
                ProductValue.create({
                    'product_id': product.id,
                    'lot_id': lot.id,
                    'value': (value + line.variance_unit * qty) / qty,
                    'date': end,
                    'company_id': self.company_id.id,
                    'description': self.env._('Фактична собівартість: %s', self.name),
                })
                lot._update_standard_price()

    def _post_entry(self):
        self.ensure_one()
        if not self.journal_id or not self.variance_account_id:
            return
        wip = self.variance_account_id
        lines = []

        def add(account, amount, label):
            """Dt account / Ct wip for a positive amount, the reverse for a negative one."""
            if not account or self.currency_id.is_zero(amount):
                return
            lines.append((0, 0, {'name': label, 'account_id': account.id,
                                 'debit': max(amount, 0.0), 'credit': max(-amount, 0.0)}))
            lines.append((0, 0, {'name': label, 'account_id': wip.id,
                                 'debit': max(-amount, 0.0), 'credit': max(amount, 0.0)}))

        if self.close_expense_accounts:
            # Actual expenses of the items: Dt 23 Ct 91 (the turnover of the period)
            for item in self.plan_id.item_ids:
                for account in item.account_ids - wip:
                    groups = self.env['account.move.line']._read_group([
                        ('account_id', '=', account.id),
                        ('parent_state', '=', 'posted'),
                        ('date', '>=', self.date_from),
                        ('date', '<=', self.date_to),
                        ('company_id', '=', self.company_id.id),
                    ], aggregates=['balance:sum'])
                    balance = groups[0][0] if groups else 0.0
                    add(account, -balance, self.env._('Закриття статті «%s» на виробництво', item.name))
        for line in self.line_ids:
            accounts = line.product_id.product_tmpl_id.get_product_accounts()
            label = self.env._('Відхилення собівартості: %s', line.product_id.display_name)
            add(accounts.get('stock_valuation'), line.variance_stock, label)
            add(accounts.get('expense'), line.variance_sold, label)
        if self.close_expense_accounts and self.line_ids:
            # Elevator expenses not recovered by the tariffs: to the cost of sales
            expense = self.line_ids[0].product_id.product_tmpl_id.get_product_accounts().get('expense')
            add(expense, -self.elevator_result,
                self.env._('Витрати елеватора, не відшкодовані тарифами'))
        if lines:
            move = self.env['account.move'].create({
                'journal_id': self.journal_id.id,
                'date': self.date_to,
                'ref': self.name,
                'line_ids': lines,
            })
            move.action_post()
            self.move_id = move

    def action_draft(self):
        for rec in self:
            if rec.state == 'posted':
                raise UserError(self.env._('Проведене закриття не можна повернути в чернетку.'))
        self.write({'state': 'draft'})
        self.line_ids.unlink()


class CostClosingLine(models.Model):
    _name = 'l10n_ua.cost.closing.line'
    _description = 'Закриття місяця: продукт'
    _order = 'closing_id, id'

    closing_id = fields.Many2one('l10n_ua.cost.closing', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='closing_id.company_id', store=True)
    currency_id = fields.Many2one(related='closing_id.currency_id')
    state = fields.Selection(related='closing_id.state', store=True)
    date_from = fields.Date(related='closing_id.date_from', store=True)
    date_to = fields.Date(related='closing_id.date_to', store=True)
    product_id = fields.Many2one('product.product', string='Продукт', required=True)
    production_ids = fields.Many2many('mrp.production', string='Виробничі замовлення')
    planned_qty = fields.Float(string='План, т', digits=(16, 3))
    actual_qty = fields.Float(string='Факт, т', digits=(16, 3))
    plan_unit = fields.Monetary(string='Планова собівартість 1 т')
    material_standard = fields.Monetary(string='Сировина за нормою і план. цінами')
    material_actual = fields.Monetary(string='Сировина фактично')
    price_variance = fields.Monetary(string='Відхилення: ціна сировини')
    usage_variance = fields.Monetary(string='Відхилення: норма споживання')
    conversion_plan = fields.Monetary(string='Переробка: план на плановий обсяг')
    conversion_applied = fields.Monetary(string='Переробка: за плановою ставкою')
    elevator_applied = fields.Monetary(string='Елеватор: відвантаження у виробництво')
    actual_conversion = fields.Monetary(string='Переробка: фактично')
    spending_variance = fields.Monetary(string='Відхилення: витрати переробки')
    volume_variance = fields.Monetary(string='Відхилення: обсяг виробництва')
    applied_unit = fields.Monetary(string='Собівартість 1 т до закриття', compute='_compute_units', store=True)
    actual_unit = fields.Monetary(string='Фактична собівартість 1 т', compute='_compute_units', store=True)
    variance_unit = fields.Monetary(string='Дооцінка на 1 т', compute='_compute_units', store=True)
    unit_vs_plan = fields.Monetary(string='Факт − план на 1 т', compute='_compute_units', store=True)
    stock_qty = fields.Float(string='Залишок на кінець, т', digits=(16, 3))
    variance_stock = fields.Monetary(string='Різниця на залишок')
    variance_sold = fields.Monetary(string='Різниця на продане')

    @api.depends('actual_qty', 'material_actual', 'conversion_applied', 'elevator_applied',
                 'actual_conversion', 'plan_unit')
    def _compute_units(self):
        for line in self:
            qty = line.actual_qty
            applied = line.material_actual + line.conversion_applied + line.elevator_applied
            actual = line.material_actual + line.actual_conversion + line.elevator_applied
            line.applied_unit = applied / qty if qty else 0.0
            line.actual_unit = actual / qty if qty else 0.0
            line.variance_unit = (line.actual_conversion - line.conversion_applied) / qty if qty else 0.0
            line.unit_vs_plan = line.actual_unit - line.plan_unit if qty else 0.0

    @api.model
    def _for_production(self, production):
        """Posted closing line that covers the manufacturing order."""
        if not production or not production.date_finished:
            return self.browse()
        date = fields.Datetime.context_timestamp(production, production.date_finished).date()
        return self.search([
            ('state', '=', 'posted'),
            ('product_id', '=', production.product_id.id),
            ('date_from', '<=', date),
            ('date_to', '>=', date),
            ('company_id', '=', production.company_id.id),
        ], limit=1)
