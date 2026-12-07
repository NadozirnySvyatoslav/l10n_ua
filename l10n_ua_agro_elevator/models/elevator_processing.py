from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


def drying_shrink(qty, moisture_before, moisture_after):
    """Weight lost when grain is dried from one moisture to another."""
    if moisture_before <= moisture_after or moisture_after >= 100:
        return 0.0
    return qty * (moisture_before - moisture_after) / (100.0 - moisture_after)


class ElevatorProcessing(models.Model):
    """Cleaning and / or drying of one grain batch.

    The batch goes out of its bin at its average cost and comes back as the
    same batch, smaller by the cleaning waste and the drying shrinkage. The
    grain keeps the whole value of what went in, less the conditional value
    of the return waste (received as a separate product), plus the cleaning
    and drying charges at the elevator tariffs.
    """
    _name = 'l10n_ua.elevator.processing'
    _description = 'Доробка зерна (очищення, сушіння)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Номер', default='/', copy=False, readonly=True)
    date = fields.Datetime(string='Дата', required=True, default=fields.Datetime.now, tracking=True)
    company_id = fields.Many2one(
        'res.company', string='Компанія', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    lot_id = fields.Many2one(
        'stock.lot', string='Партія', required=True, tracking=True,
        domain="[('l10n_ua_is_grain', '=', True), ('company_id', 'in', [company_id, False])]")
    product_id = fields.Many2one(related='lot_id.product_id', string='Культура', store=True)
    partner_id = fields.Many2one(related='lot_id.l10n_ua_supplier_id', string='Постачальник', store=True)
    harvest_year = fields.Integer(related='lot_id.l10n_ua_harvest_year', string='Рік урожаю', store=True)
    location_id = fields.Many2one(
        'stock.location', string='Силос до доробки', required=True,
        domain="[('usage', '=', 'internal'), ('company_id', 'in', [company_id, False])]")
    location_dest_id = fields.Many2one(
        'stock.location', string='Силос після доробки', required=True,
        domain="[('usage', '=', 'internal'), ('company_id', 'in', [company_id, False])]")
    qty_before = fields.Float(string='Фізична вага до доробки, т', digits=(16, 3), required=True)

    do_cleaning = fields.Boolean(string='Очищення', tracking=True)
    impurity_before = fields.Float(string='Смітна домішка до, %', digits=(5, 2))
    impurity_after = fields.Float(string='Смітна домішка після, %', digits=(5, 2))
    cleaning_loss_pct = fields.Float(
        string='Відходи очищення, %', digits=(5, 2),
        compute='_compute_cleaning_loss_pct', store=True, readonly=False)
    waste_qty = fields.Float(
        string='Відходи очищення, т', digits=(16, 3),
        compute='_compute_quantities', store=True, readonly=False)
    qty_after_cleaning = fields.Float(
        string='Після очищення, т', digits=(16, 3), compute='_compute_quantities', store=True)

    do_drying = fields.Boolean(string='Сушіння', tracking=True)
    moisture_before = fields.Float(string='Вологість до, %', digits=(5, 2))
    moisture_after = fields.Float(string='Вологість після, %', digits=(5, 2))
    moisture_removed = fields.Float(
        string='Знято вологи, п.п.', digits=(5, 2), compute='_compute_quantities', store=True)
    shrink_qty = fields.Float(
        string='Усушка, т', digits=(16, 3), compute='_compute_quantities', store=True, readonly=False,
        help='Розраховується як вага після очищення × (W1 − W2) / (100 − W2); '
             'можна виправити за фактичним зважуванням.')
    qty_after = fields.Float(
        string='Після доробки, т', digits=(16, 3), compute='_compute_quantities', store=True)

    waste_product_id = fields.Many2one(
        'product.product', string='Товар відходів',
        default=lambda self: self.env.company.l10n_ua_elevator_waste_product_id)
    waste_price = fields.Monetary(
        string='Умовна вартість відходів, грн/т',
        compute='_compute_waste_price', store=True, readonly=False)

    cost_ids = fields.One2many('l10n_ua.elevator.cost', 'processing_id', string='Витрати доробки')
    move_ids = fields.One2many('stock.move', 'l10n_ua_processing_id', string='Переміщення')
    waste_move_id = fields.Many2one('stock.move', string='Оприбуткування відходів', readonly=True, copy=False)

    value_before = fields.Monetary(string='Вартість до доробки', compute='_compute_values')
    unit_cost_before = fields.Monetary(string='Вартість 1 т до', compute='_compute_values')
    cleaning_cost = fields.Monetary(string='Вартість очищення', compute='_compute_values')
    drying_cost = fields.Monetary(string='Вартість сушіння', compute='_compute_values')
    waste_value = fields.Monetary(string='Відходи (зменшують вартість)', compute='_compute_values')
    value_after = fields.Monetary(string='Вартість після доробки', compute='_compute_values')
    unit_cost_after = fields.Monetary(string='Вартість 1 т після', compute='_compute_values')

    state = fields.Selection(
        [('draft', 'Чернетка'), ('done', 'Проведено'), ('cancel', 'Скасовано')],
        string='Статус', default='draft', required=True, tracking=True, copy=False)
    note = fields.Text(string='Примітка')

    @api.onchange('lot_id')
    def _onchange_lot_id(self):
        lot = self.lot_id
        if not lot:
            return
        quants = lot.quant_ids.filtered(lambda q: q.location_id.usage == 'internal' and q.quantity > 0)
        if quants and (not self.location_id or self.location_id not in quants.location_id):
            self.location_id = quants[0].location_id
        if not self.location_dest_id:
            self.location_dest_id = self.location_id
        self.qty_before = sum(quants.filtered(lambda q: q.location_id == self.location_id).mapped('quantity'))
        self.moisture_before = lot.l10n_ua_moisture
        self.impurity_before = lot.l10n_ua_impurity
        base_moisture = self.company_id.l10n_ua_elevator_base_moisture
        self.do_drying = lot.l10n_ua_moisture > base_moisture
        self.moisture_after = min(lot.l10n_ua_moisture, base_moisture) if lot.l10n_ua_moisture else base_moisture
        self.impurity_after = 0.0

    @api.depends('impurity_before', 'impurity_after', 'do_cleaning')
    def _compute_cleaning_loss_pct(self):
        for rec in self:
            rec.cleaning_loss_pct = max(0.0, rec.impurity_before - rec.impurity_after) if rec.do_cleaning else 0.0

    @api.depends('waste_product_id')
    def _compute_waste_price(self):
        for rec in self:
            if not rec.waste_price:
                rec.waste_price = rec.waste_product_id.standard_price

    @api.depends('qty_before', 'do_cleaning', 'cleaning_loss_pct', 'do_drying',
                 'moisture_before', 'moisture_after')
    def _compute_quantities(self):
        for rec in self:
            waste = rec.qty_before * rec.cleaning_loss_pct / 100.0 if rec.do_cleaning else 0.0
            uom = rec.product_id.uom_id
            rec.waste_qty = uom.round(waste) if uom else round(waste, 3)
            rec.qty_after_cleaning = rec.qty_before - rec.waste_qty
            if rec.do_drying:
                rec.moisture_removed = max(0.0, rec.moisture_before - rec.moisture_after)
                shrink = drying_shrink(rec.qty_after_cleaning, rec.moisture_before, rec.moisture_after)
                rec.shrink_qty = uom.round(shrink) if uom else round(shrink, 3)
            else:
                rec.moisture_removed = 0.0
                rec.shrink_qty = 0.0
            rec.qty_after = rec.qty_after_cleaning - rec.shrink_qty

    @api.onchange('waste_qty', 'shrink_qty')
    def _onchange_manual_qty(self):
        for rec in self:
            rec.qty_after_cleaning = rec.qty_before - rec.waste_qty
            rec.qty_after = rec.qty_after_cleaning - rec.shrink_qty

    @api.depends('state', 'lot_id', 'qty_before', 'waste_qty', 'qty_after', 'waste_price',
                 'qty_after_cleaning', 'moisture_removed', 'cost_ids.amount', 'move_ids.value')
    def _compute_values(self):
        for rec in self:
            currency = rec.currency_id
            if rec.state == 'done':
                out = rec.move_ids.filtered(lambda m: m.l10n_ua_processing_role == 'out')
                rec.value_before = sum(out.mapped('value'))
                costs = rec.cost_ids
                rec.cleaning_cost = sum(costs.filtered(lambda c: c.operation == 'cleaning').mapped('amount'))
                rec.drying_cost = sum(costs.filtered(lambda c: c.operation == 'drying').mapped('amount'))
            else:
                rec.value_before = currency.round(rec.lot_id.l10n_ua_unit_cost * rec.qty_before)
                cleaning, drying = rec._prepare_cost_amounts()
                rec.cleaning_cost = cleaning[1]
                rec.drying_cost = drying[1]
            rec.unit_cost_before = rec.value_before / rec.qty_before if rec.qty_before else 0.0
            rec.waste_value = currency.round(rec.waste_qty * rec.waste_price)
            rec.value_after = rec.value_before - rec.waste_value + rec.cleaning_cost + rec.drying_cost
            rec.unit_cost_after = rec.value_after / rec.qty_after if rec.qty_after else 0.0

    def _prepare_cost_amounts(self):
        """(tariff, amount, basis) for cleaning and for drying."""
        self.ensure_one()
        Tariff = self.env['l10n_ua.elevator.tariff']
        date = fields.Datetime.context_timestamp(self, self.date).date() if self.date else fields.Date.today()
        result = []
        for operation, enabled, basis in (
                ('cleaning', self.do_cleaning, self.qty_before),
                ('drying', self.do_drying, self.qty_after_cleaning * self.moisture_removed)):
            tariff = Tariff._get_tariff(operation, self.product_id, date, self.company_id) if enabled else Tariff
            amount = self.currency_id.round(basis * tariff.rate) if tariff else 0.0
            result.append((tariff, amount, basis))
        return result

    @api.constrains('qty_before', 'waste_qty', 'shrink_qty', 'moisture_before', 'moisture_after')
    def _check_quantities(self):
        for rec in self:
            if rec.qty_before <= 0:
                raise ValidationError(self.env._('Вкажіть фізичну вагу партії до доробки.'))
            if rec.waste_qty < 0 or rec.shrink_qty < 0 or rec.qty_after <= 0:
                raise ValidationError(self.env._('Відходи й усушка не можуть перевищувати вагу партії.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('l10n_ua.elevator.processing') or '/'
        return super().create(vals_list)

    def unlink(self):
        if any(rec.state == 'done' for rec in self):
            raise UserError(self.env._('Проведену доробку не можна видалити.'))
        return super().unlink()

    def action_done(self):
        for rec in self:
            if rec.state != 'draft':
                continue
            if not rec.do_cleaning and not rec.do_drying:
                raise UserError(self.env._('Позначте очищення, сушіння або обидві операції.'))
            if rec.waste_qty and not rec.waste_product_id:
                raise UserError(self.env._(
                    'Вкажіть товар для відходів очищення (Налаштування → Елеватор).'))
            rec._process()
        return True

    def _new_move(self, product, qty, location, location_dest, role, lot=None):
        self.ensure_one()
        move = self.env['stock.move'].create({
            'product_id': product.id,
            'product_uom': product.uom_id.id,
            'product_uom_qty': qty,
            'location_id': location.id,
            'location_dest_id': location_dest.id,
            'company_id': self.company_id.id,
            'origin': self.name,
            'l10n_ua_processing_id': self.id,
            'l10n_ua_processing_role': role,
        })
        move._action_confirm()
        move.move_line_ids.unlink()
        self.env['stock.move.line'].create({
            'move_id': move.id,
            'product_id': product.id,
            'product_uom_id': product.uom_id.id,
            'location_id': location.id,
            'location_dest_id': location_dest.id,
            'lot_id': lot.id if lot else False,
            'quantity': qty,
            'picked': True,
        })
        move.picked = True
        return move

    def _process(self):
        self.ensure_one()
        lot = self.lot_id
        uom = self.product_id.uom_id
        available = sum(lot.quant_ids.filtered(lambda q: q.location_id == self.location_id).mapped('quantity'))
        if uom.compare(self.qty_before, available) > 0:
            raise UserError(self.env._(
                'У силосі %(loc)s партії %(lot)s лише %(qty)s т, а до доробки вказано %(need)s т.',
                loc=self.location_id.display_name, lot=lot.name, qty=available, need=self.qty_before))
        processing_location = self.company_id._l10n_ua_elevator_processing_location()
        ctx = dict(self.env.context, l10n_ua_skip_quality_check=True)
        Move = self.env['stock.move'].with_context(ctx)
        date = self.date

        out_move = self.with_context(ctx)._new_move(
            self.product_id, self.qty_before, self.location_id, processing_location, 'out', lot)
        out_move._action_done()
        out_move._l10n_ua_set_date(date)

        grain_move = self.with_context(ctx)._new_move(
            self.product_id, self.qty_after, processing_location, self.location_dest_id, 'grain', lot)
        date_doc = fields.Datetime.context_timestamp(self, date).date()
        cost_vals = []
        for (tariff, amount, basis), operation in zip(self._prepare_cost_amounts(), ('cleaning', 'drying')):
            if not tariff or self.currency_id.is_zero(amount):
                continue
            cost_vals.append({
                'date': date_doc,
                'operation': operation,
                'tariff_id': tariff.id,
                'basis_qty': basis,
                'rate': tariff.rate,
                'amount': amount,
                'lot_id': lot.id,
                'move_id': grain_move.id,
                'processing_id': self.id,
                'company_id': self.company_id.id,
            })
        self.env['l10n_ua.elevator.cost'].create(cost_vals)
        moves = grain_move
        if self.waste_qty and uom.compare(self.waste_qty, 0) > 0:
            waste_lot = None
            if self.waste_product_id.tracking != 'none':
                waste_lot = self.env['stock.lot'].create({
                    'name': '%s/відходи' % lot.name,
                    'product_id': self.waste_product_id.id,
                    'company_id': self.company_id.id,
                    'l10n_ua_harvest_year': lot.l10n_ua_harvest_year,
                    'l10n_ua_supplier_id': lot.l10n_ua_supplier_id.id,
                })
            waste_move = self.with_context(ctx)._new_move(
                self.waste_product_id, self.waste_qty, processing_location, self.location_dest_id,
                'waste', waste_lot)
            self.waste_move_id = waste_move
            moves |= waste_move
        Move.browse(moves.ids)._action_done()
        moves._l10n_ua_set_date(date)
        moves._set_value()
        lot.write({
            'l10n_ua_moisture': self.moisture_after if self.do_drying else lot.l10n_ua_moisture,
            'l10n_ua_impurity': self.impurity_after if self.do_cleaning else lot.l10n_ua_impurity,
        })
        self.state = 'done'
        self.message_post(body=self.env._(
            '%(before)s т → %(after)s т (відходи %(waste)s т, усушка %(shrink)s т). '
            'Вартість партії: %(value_before)s → %(value_after)s.',
            before=self.qty_before, after=self.qty_after, waste=self.waste_qty, shrink=self.shrink_qty,
            value_before=self.currency_id.format(self.value_before),
            value_after=self.currency_id.format(grain_move.value)))

    def action_cancel(self):
        if any(rec.state == 'done' for rec in self):
            raise UserError(self.env._('Проведену доробку не можна скасувати.'))
        self.write({'state': 'cancel'})

    def action_draft(self):
        self.filtered(lambda r: r.state == 'cancel').write({'state': 'draft'})
