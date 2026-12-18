from odoo import api, fields, models
from odoo.exceptions import UserError

QUALITY_STATES = [
    ('pending', 'Очікує аналізу'),
    ('approved', 'Схвалено'),
    ('blocked', 'Заблоковано'),
    ('rejected', 'Брак'),
]

# Lots in these states cannot be reserved, shipped or consumed.
UNAVAILABLE_QUALITY_STATES = ('pending', 'blocked', 'rejected')


class StockLot(models.Model):
    _inherit = 'stock.lot'

    l10n_ua_is_grain = fields.Boolean(related='product_id.l10n_ua_is_grain', string='Зерно')
    l10n_ua_harvest_year = fields.Integer(string='Рік урожаю', index=True, tracking=True)
    l10n_ua_supplier_id = fields.Many2one('res.partner', string='Постачальник', index=True)
    l10n_ua_purchase_id = fields.Many2one('purchase.order', string='Замовлення на закупівлю')
    l10n_ua_moisture = fields.Float(string='Вологість, %', digits=(5, 2), tracking=True)
    l10n_ua_impurity = fields.Float(string='Смітна домішка, %', digits=(5, 2), tracking=True)
    l10n_ua_grain_class = fields.Char(string='Клас', tracking=True)
    l10n_ua_quality_state = fields.Selection(
        QUALITY_STATES, string='Статус якості', default='approved', required=True,
        index=True, tracking=True, copy=False)
    l10n_ua_quality_note = fields.Text(string='Висновок лабораторії')
    l10n_ua_is_available = fields.Boolean(
        string='Доступна до реалізації', compute='_compute_l10n_ua_is_available',
        help='Схвалена лабораторією і є залишок.')
    l10n_ua_unit_cost = fields.Monetary(
        string='Вартість 1 т', currency_field='company_currency_id',
        compute='_compute_l10n_ua_unit_cost',
        help='Середня вартість одиниці партії: вартість залишку / кількість.')
    l10n_ua_cost_ids = fields.One2many('l10n_ua.elevator.cost', 'lot_id', string='Витрати елеватора')
    l10n_ua_purchase_price = fields.Float(
        string='Ціна закупівлі', digits='Product Price',
        compute='_compute_l10n_ua_cost_breakdown')
    l10n_ua_elevator_cost = fields.Monetary(
        string='Сума витрат елеватора', currency_field='company_currency_id',
        compute='_compute_l10n_ua_cost_breakdown')

    @api.model_create_multi
    def create(self, vals_list):
        Product = self.env['product.product']
        for vals in vals_list:
            if 'l10n_ua_quality_state' in vals or not vals.get('product_id'):
                continue
            if Product.browse(vals['product_id']).l10n_ua_lot_quality_check:
                vals['l10n_ua_quality_state'] = 'pending'
        return super().create(vals_list)

    @api.depends('product_qty')
    def _compute_l10n_ua_unit_cost(self):
        for lot in self:
            qty = lot.product_qty
            lot.l10n_ua_unit_cost = lot.total_value / qty if qty and lot.lot_valuated else 0.0

    @api.depends('l10n_ua_quality_state', 'product_qty')
    def _compute_l10n_ua_is_available(self):
        for lot in self:
            lot.l10n_ua_is_available = lot.l10n_ua_quality_state == 'approved' and lot.product_qty > 0

    @api.depends('l10n_ua_cost_ids.amount', 'l10n_ua_purchase_id')
    def _compute_l10n_ua_cost_breakdown(self):
        for lot in self:
            line = lot.l10n_ua_purchase_id.order_line.filtered(lambda l: l.product_id == lot.product_id)[:1]
            lot.l10n_ua_purchase_price = line.price_unit if line else 0.0
            lot.l10n_ua_elevator_cost = sum(lot.l10n_ua_cost_ids.mapped('amount'))

    def _l10n_ua_set_quality(self, state, note=None):
        for lot in self:
            vals = {'l10n_ua_quality_state': state}
            if note:
                vals['l10n_ua_quality_note'] = note
            lot.write(vals)
        if state in UNAVAILABLE_QUALITY_STATES:
            self._l10n_ua_release_reservations()

    def _l10n_ua_release_reservations(self):
        """A lot that is no longer available keeps no reservations: the moves
        are reserved again from the approved lots, so a delivery never looks
        ready with goods it may not ship."""
        lines = self.env['stock.move.line'].search([
            ('lot_id', 'in', self.ids),
            ('move_id', '!=', False),
            ('state', 'not in', ('done', 'cancel')),
        ])
        moves = lines.move_id
        if moves:
            moves._do_unreserve()
            moves._action_assign()

    def action_l10n_ua_quality_approve(self):
        self._l10n_ua_set_quality('approved')

    def action_l10n_ua_quality_block(self):
        self._l10n_ua_set_quality('blocked')

    def action_l10n_ua_quality_reject(self):
        self._l10n_ua_set_quality('rejected')

    def action_l10n_ua_quality_pending(self):
        self._l10n_ua_set_quality('pending')

    def _l10n_ua_check_quality(self):
        bad = self.filtered(lambda l: l.l10n_ua_quality_state in UNAVAILABLE_QUALITY_STATES)
        if bad:
            labels = dict(QUALITY_STATES)
            raise UserError(self.env._(
                'Партія %(lots)s має статус якості «%(state)s»: її не можна відвантажити '
                'чи передати у виробництво до схвалення лабораторією.',
                lots=', '.join(bad.mapped('display_name')),
                state=labels[bad[0].l10n_ua_quality_state]))

    def action_l10n_ua_open_costs(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Витрати елеватора: %s', self.display_name),
            'res_model': 'l10n_ua.elevator.cost',
            'view_mode': 'list,pivot',
            'domain': [('lot_id', '=', self.id)],
            'context': {'default_lot_id': self.id},
        }
