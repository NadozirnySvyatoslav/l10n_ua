from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


def credit_weight(net, moisture, impurity, base_moisture, base_impurity):
    """Credit (заліковa) weight by the Duval formula: the net weight reduced
    to the basic moisture and impurity. Better-than-basic values add nothing."""
    a = 100.0 * max(0.0, moisture - base_moisture) / (100.0 - base_moisture) if base_moisture < 100 else 0.0
    b = 100.0 * max(0.0, impurity - base_impurity) / (100.0 - base_impurity) if base_impurity < 100 else 0.0
    loss_pct = 100.0 - (100.0 - a) * (100.0 - b) / 100.0
    return net * (1 - loss_pct / 100.0)


class ElevatorReceipt(models.Model):
    """Grain received at the elevator from a supplier.

    Weighing (gross/tare/net), laboratory indicators and harvest year are
    recorded here; on receiving, the purchase order receipt is validated for
    the net weight into a new batch (lot), and the delivery, acceptance and
    laboratory charges are added to the value of that batch.
    """
    _name = 'l10n_ua.elevator.receipt'
    _description = 'Приймання зерна на елеватор'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Номер', default='/', copy=False, readonly=True)
    date = fields.Datetime(string='Дата', required=True, default=fields.Datetime.now, tracking=True)
    company_id = fields.Many2one(
        'res.company', string='Компанія', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    partner_id = fields.Many2one('res.partner', string='Постачальник', required=True, tracking=True)
    purchase_id = fields.Many2one(
        'purchase.order', string='Замовлення на закупівлю', required=True, tracking=True,
        # Before a supplier is chosen any confirmed order may be picked: the
        # supplier then comes from the order
        domain="[('state', '=', 'purchase'), ('company_id', '=', company_id)]"
               " + ([('partner_id', 'child_of', partner_id)] if partner_id else [])")
    product_id = fields.Many2one(
        'product.product', string='Культура', required=True, tracking=True,
        domain="[('l10n_ua_is_grain', '=', True)]")
    price_unit = fields.Float(
        string='Ціна з поля, грн/т', digits='Product Price', compute='_compute_price_unit')
    harvest_year = fields.Integer(
        string='Рік урожаю', required=True, tracking=True,
        default=lambda self: fields.Date.context_today(self).year)
    vehicle = fields.Char(string='Автомобіль')
    driver = fields.Char(string='Водій')
    waybill = fields.Char(string='ТТН')
    gross_weight = fields.Float(string='Брутто, т', digits=(16, 3), tracking=True)
    tare_weight = fields.Float(string='Тара, т', digits=(16, 3), tracking=True)
    net_weight = fields.Float(
        string='Нетто (фізична вага), т', digits=(16, 3), compute='_compute_weights', store=True)
    moisture = fields.Float(string='Вологість, %', digits=(5, 2), tracking=True)
    impurity = fields.Float(string='Смітна домішка, %', digits=(5, 2), tracking=True)
    grain_class = fields.Char(string='Клас', tracking=True)
    test_weight = fields.Float(string='Натура, г/л', digits=(6, 1))
    protein = fields.Float(string='Білок, %', digits=(5, 2))
    credit_weight = fields.Float(
        string='Залікова вага, т', digits=(16, 3), compute='_compute_weights', store=True,
        help='Вага, приведена до базисної вологості та смітної домішки (формула Дюваля). '
             'Довідково: оприбутковується фізична вага, а втрати фіксуються доробкою.')
    lab_state = fields.Selection(
        [('pending', 'Очікує аналізу'), ('approved', 'Схвалено'), ('rejected', 'Брак')],
        string='Лабораторія', default='pending', required=True, tracking=True)
    lab_note = fields.Text(string='Висновок лабораторії')
    with_delivery = fields.Boolean(
        string='Доставка нашим транспортом', default=True,
        help='Нарахувати витрати доставки від поля за тарифом.')
    location_dest_id = fields.Many2one(
        'stock.location', string='Силос / склад', required=True,
        domain="[('usage', '=', 'internal'), ('company_id', 'in', [company_id, False])]")
    lot_id = fields.Many2one('stock.lot', string='Партія', readonly=True, copy=False, index=True)
    move_id = fields.Many2one('stock.move', string='Переміщення', readonly=True, copy=False)
    cost_ids = fields.One2many('l10n_ua.elevator.cost', 'receipt_id', string='Витрати елеватора')
    purchase_amount = fields.Monetary(string='Вартість закупівлі', compute='_compute_amounts')
    cost_amount = fields.Monetary(string='Витрати приймання', compute='_compute_amounts')
    total_amount = fields.Monetary(string='Вартість партії', compute='_compute_amounts')
    unit_cost = fields.Monetary(string='Вартість 1 т', compute='_compute_amounts')
    state = fields.Selection(
        [('draft', 'Чернетка'), ('done', 'Прийнято'), ('cancel', 'Скасовано')],
        string='Статус', default='draft', required=True, tracking=True, copy=False)
    note = fields.Text(string='Примітка')

    @api.depends('gross_weight', 'tare_weight', 'moisture', 'impurity', 'company_id')
    def _compute_weights(self):
        for rec in self:
            rec.net_weight = max(0.0, rec.gross_weight - rec.tare_weight)
            rec.credit_weight = credit_weight(
                rec.net_weight, rec.moisture, rec.impurity,
                rec.company_id.l10n_ua_elevator_base_moisture,
                rec.company_id.l10n_ua_elevator_base_impurity)

    @api.depends('purchase_id', 'product_id')
    def _compute_price_unit(self):
        for rec in self:
            line = rec._purchase_line()
            rec.price_unit = line.price_unit if line else 0.0

    @api.depends('net_weight', 'price_unit', 'cost_ids.amount')
    def _compute_amounts(self):
        for rec in self:
            rec.purchase_amount = rec.currency_id.round(rec.net_weight * rec.price_unit)
            rec.cost_amount = sum(rec.cost_ids.mapped('amount'))
            rec.total_amount = rec.purchase_amount + rec.cost_amount
            rec.unit_cost = rec.total_amount / rec.net_weight if rec.net_weight else 0.0

    @api.onchange('purchase_id')
    def _onchange_purchase_id(self):
        if self.purchase_id:
            self.partner_id = self.purchase_id.partner_id
            grain = self.purchase_id.order_line.product_id.filtered('l10n_ua_is_grain')
            if len(grain) == 1:
                self.product_id = grain

    @api.onchange('company_id')
    def _onchange_company_id(self):
        if not self.location_dest_id:
            self.location_dest_id = self.company_id.l10n_ua_elevator_location_id

    @api.constrains('gross_weight', 'tare_weight', 'moisture', 'impurity')
    def _check_values(self):
        for rec in self:
            if rec.gross_weight < 0 or rec.tare_weight < 0 or rec.tare_weight > rec.gross_weight:
                raise ValidationError(self.env._('Тара не може бути більшою за брутто.'))
            for value in (rec.moisture, rec.impurity):
                if value < 0 or value > 100:
                    raise ValidationError(self.env._('Вологість і смітна домішка — від 0 до 100%.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('l10n_ua.elevator.receipt') or '/'
        return super().create(vals_list)

    def unlink(self):
        if any(rec.state == 'done' for rec in self):
            raise UserError(self.env._('Прийняте зерно не можна видалити — спершу скасуйте приймання.'))
        return super().unlink()

    def _purchase_line(self):
        self.ensure_one()
        return self.purchase_id.order_line.filtered(lambda l: l.product_id == self.product_id)[:1]

    def _lot_name(self):
        self.ensure_one()
        return '%s/%s/%s' % (self.harvest_year, self.partner_id.ref or self.partner_id.id, self.name)

    def _prepare_lot_vals(self):
        self.ensure_one()
        vals = {
            'name': self._lot_name(),
            'product_id': self.product_id.id,
            'company_id': self.company_id.id,
            'l10n_ua_harvest_year': self.harvest_year,
            'l10n_ua_supplier_id': self.partner_id.commercial_partner_id.id,
            'l10n_ua_purchase_id': self.purchase_id.id,
            'l10n_ua_moisture': self.moisture,
            'l10n_ua_impurity': self.impurity,
            'l10n_ua_grain_class': self.grain_class,
        }
        if self.lab_state != 'pending':
            vals['l10n_ua_quality_state'] = 'approved' if self.lab_state == 'approved' else 'rejected'
        return vals

    def _prepare_cost_lines(self):
        """Delivery, acceptance and laboratory charges at the elevator tariffs."""
        self.ensure_one()
        Tariff = self.env['l10n_ua.elevator.tariff']
        date = fields.Datetime.context_timestamp(self, self.date).date()
        operations = ['acceptance', 'laboratory']
        if self.with_delivery:
            operations.insert(0, 'delivery')
        vals = []
        for operation in operations:
            tariff = Tariff._get_tariff(operation, self.product_id, date, self.company_id)
            if not tariff:
                continue
            vals.append({
                'date': date,
                'operation': operation,
                'tariff_id': tariff.id,
                'basis_qty': self.net_weight,
                'rate': tariff.rate,
                'amount': self.currency_id.round(self.net_weight * tariff.rate),
                'receipt_id': self.id,
                'company_id': self.company_id.id,
            })
        return vals

    def _find_purchase_move(self):
        self.ensure_one()
        line = self._purchase_line()
        if not line:
            raise UserError(self.env._(
                'У замовленні %(po)s немає рядка з товаром %(product)s.',
                po=self.purchase_id.name, product=self.product_id.display_name))
        moves = line.move_ids.filtered(
            lambda m: m.state not in ('done', 'cancel') and m.picking_code == 'incoming')
        if not moves:
            raise UserError(self.env._(
                'За замовленням %s немає неприйнятого надходження: усе вже прийнято або скасовано.',
                self.purchase_id.name))
        return moves[0]

    def action_receive(self):
        for rec in self:
            if rec.state != 'draft':
                continue
            if rec.net_weight <= 0:
                raise UserError(self.env._('Вкажіть брутто і тару: вага нетто дорівнює нулю.'))
            if not rec.location_dest_id:
                raise UserError(self.env._('Вкажіть силос або склад, куди приймається зерно.'))
            rec._receive()
        return True

    def _receive(self):
        self.ensure_one()
        move = self._find_purchase_move()
        picking = move.picking_id
        lot = self.env['stock.lot'].create(self._prepare_lot_vals())
        # Receive only this truck / batch: the rest of the order stays in a backorder.
        picking.move_ids.filtered(lambda m: m != move and m.state not in ('done', 'cancel')).move_line_ids.unlink()
        picking.move_ids.filtered(lambda m: m != move and m.state not in ('done', 'cancel')).write({'quantity': 0})
        move.move_line_ids.unlink()
        qty = self.product_id.uom_id._compute_quantity(self.net_weight, move.product_uom)
        self.env['stock.move.line'].create({
            'move_id': move.id,
            'picking_id': picking.id,
            'product_id': self.product_id.id,
            'product_uom_id': move.product_uom.id,
            'location_id': move.location_id.id,
            'location_dest_id': self.location_dest_id.id,
            'lot_id': lot.id,
            'quantity': qty,
            'picked': True,
        })
        move.picked = True
        costs = self.env['l10n_ua.elevator.cost'].create([
            dict(vals, lot_id=lot.id, move_id=move.id) for vals in self._prepare_cost_lines()])
        picking.with_context(l10n_ua_skip_quality_check=True)._action_done()
        done_move = move if move.state == 'done' else picking.move_ids.filtered(
            lambda m: m.state == 'done' and m.product_id == self.product_id)[:1]
        # Document date, not the moment of clicking: the average cost of the
        # batch is computed in the order of the moves.
        done_move._l10n_ua_set_date(self.date)
        costs.move_id = done_move
        done_move._set_value()
        self.write({'state': 'done', 'lot_id': lot.id, 'move_id': done_move.id})
        self.message_post(body=self.env._(
            'Прийнято %(qty)s т у партію %(lot)s, вартість %(value)s.',
            qty=self.net_weight, lot=lot.name,
            value=self.currency_id.format(done_move.value)))

    def action_lab_approve(self):
        self.write({'lab_state': 'approved'})
        self.lot_id.action_l10n_ua_quality_approve()

    def action_lab_reject(self):
        self.write({'lab_state': 'rejected'})
        self.lot_id.action_l10n_ua_quality_reject()

    def action_cancel(self):
        for rec in self:
            if rec.state == 'done':
                raise UserError(self.env._(
                    'Приймання %s уже проведене. Поверніть зерно постачальнику з надходження замовлення.',
                    rec.name))
        self.write({'state': 'cancel'})

    def action_draft(self):
        self.filtered(lambda r: r.state == 'cancel').write({'state': 'draft'})

    def action_open_lot(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'stock.lot',
            'res_id': self.lot_id.id,
            'view_mode': 'form',
        }
