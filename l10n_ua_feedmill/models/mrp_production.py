from odoo import api, fields, models


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    l10n_ua_cost_plan_id = fields.Many2one(
        'l10n_ua.cost.plan', string='План собівартості', copy=False, index='btree_not_null',
        help='Затверджений план періоду, з якого взято планові ставки переробки.')
    l10n_ua_conversion_rate = fields.Float(
        string='Переробка (план), грн/т', digits='Product Price', copy=False)
    l10n_ua_elevator_rate = fields.Float(
        string='Елеватор (план), грн/т', digits='Product Price', copy=False)
    l10n_ua_material_actual = fields.Monetary(
        string='Сировина фактично', currency_field='l10n_ua_currency_id',
        compute='_compute_l10n_ua_costs')
    l10n_ua_material_standard = fields.Monetary(
        string='Сировина за рецептурою і плановими цінами', currency_field='l10n_ua_currency_id',
        compute='_compute_l10n_ua_costs')
    l10n_ua_conversion_applied = fields.Monetary(
        string='Переробка і елеватор за плановими ставками', currency_field='l10n_ua_currency_id',
        compute='_compute_l10n_ua_costs')
    l10n_ua_finished_value = fields.Monetary(
        string='Вартість готової продукції', currency_field='l10n_ua_currency_id',
        compute='_compute_l10n_ua_costs')
    l10n_ua_unit_cost = fields.Monetary(
        string='Собівартість 1 т (до закриття)', currency_field='l10n_ua_currency_id',
        compute='_compute_l10n_ua_costs')
    l10n_ua_plan_unit_cost = fields.Float(
        string='Планова собівартість 1 т', digits='Product Price', compute='_compute_l10n_ua_costs')
    l10n_ua_currency_id = fields.Many2one(related='company_id.currency_id', string='Валюта (UA)')
    l10n_ua_grain_lot_ids = fields.Many2many(
        'stock.lot', string='Партії зерна', compute='_compute_l10n_ua_grain_lots')
    l10n_ua_harvest_years = fields.Char(string='Урожаї', compute='_compute_l10n_ua_grain_lots')

    def _l10n_ua_produced_qty(self):
        self.ensure_one()
        moves = self.move_finished_ids.filtered(
            lambda m: m.product_id == self.product_id and m.state == 'done')
        return sum(m.product_uom._compute_quantity(m.quantity, m.product_id.uom_id) for m in moves)

    @api.depends('move_raw_ids.value', 'move_raw_ids.state', 'move_finished_ids.value',
                 'move_finished_ids.state', 'extra_cost')
    def _compute_l10n_ua_costs(self):
        for mo in self:
            produced = mo._l10n_ua_produced_qty()
            raw = mo.move_raw_ids.filtered(lambda m: m.state == 'done')
            mo.l10n_ua_material_actual = sum(raw.mapped('value'))
            mo.l10n_ua_material_standard = sum(
                m.l10n_ua_standard_qty * m.l10n_ua_plan_price for m in mo.move_raw_ids)
            mo.l10n_ua_conversion_applied = mo.extra_cost * produced
            finished = mo.move_finished_ids.filtered(
                lambda m: m.product_id == mo.product_id and m.state == 'done')
            mo.l10n_ua_finished_value = sum(finished.mapped('value'))
            mo.l10n_ua_unit_cost = mo.l10n_ua_finished_value / produced if produced else 0.0
            line = mo.l10n_ua_cost_plan_id._line_for(mo.product_id) if mo.l10n_ua_cost_plan_id else False
            mo.l10n_ua_plan_unit_cost = line.total_unit if line else 0.0

    @api.depends('move_raw_ids.move_line_ids.lot_id')
    def _compute_l10n_ua_grain_lots(self):
        for mo in self:
            lots = mo.move_raw_ids.move_line_ids.lot_id.filtered(lambda l: l.product_id.l10n_ua_is_grain)
            mo.l10n_ua_grain_lot_ids = lots
            years = sorted({y for y in lots.mapped('l10n_ua_harvest_year') if y})
            mo.l10n_ua_harvest_years = ', '.join(str(y) for y in years)

    def _l10n_ua_apply_plan(self):
        """Take the planned conversion and elevator rates from the approved
        plan of the period: the finished product is valued at actual raw
        materials plus these rates (`extra_cost`), before the month is closed."""
        Plan = self.env['l10n_ua.cost.plan']
        for mo in self:
            date = fields.Datetime.context_timestamp(mo, mo.date_start or fields.Datetime.now()).date()
            plan = mo.l10n_ua_cost_plan_id or Plan._find_plan(mo.product_id, date, mo.company_id)
            if not plan:
                continue
            line = plan._line_for(mo.product_id)
            cost = plan._compute_costs().get(line, {})
            vals = {
                'l10n_ua_cost_plan_id': plan.id,
                'l10n_ua_conversion_rate': cost.get('conversion', 0.0),
                'l10n_ua_elevator_rate': cost.get('elevator', 0.0),
            }
            if not mo.extra_cost:
                vals['extra_cost'] = cost.get('conversion', 0.0) + cost.get('elevator', 0.0)
            mo.write(vals)

    def action_confirm(self):
        res = super().action_confirm()
        self.filtered(lambda mo: mo.state != 'cancel')._l10n_ua_apply_plan()
        return res
