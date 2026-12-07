from datetime import datetime, time

from odoo import api, fields, models
from odoo.exceptions import UserError


class ElevatorStorage(models.Model):
    """Monthly storage charge on the grain batches lying in the elevator.

    The charge raises the cost of each batch (a lot revaluation recorded as
    `product.value` at the end of the day), so the grain stored longer is
    dearer — including the holding's own grain of the previous harvest.
    """
    _name = 'l10n_ua.elevator.storage'
    _description = 'Нарахування зберігання зерна'
    _inherit = ['mail.thread']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Номер', default='/', copy=False, readonly=True)
    date = fields.Date(string='Дата нарахування', required=True, default=fields.Date.context_today)
    months = fields.Float(string='Місяців', default=1.0, digits=(5, 2), required=True)
    company_id = fields.Many2one(
        'res.company', string='Компанія', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    location_id = fields.Many2one(
        'stock.location', string='Елеватор', required=True,
        default=lambda self: self.env.company.l10n_ua_elevator_location_id,
        domain="[('usage', '=', 'internal'), ('company_id', 'in', [company_id, False])]")
    line_ids = fields.One2many('l10n_ua.elevator.storage.line', 'storage_id', string='Партії')
    cost_ids = fields.One2many('l10n_ua.elevator.cost', 'storage_id', string='Витрати')
    amount_total = fields.Monetary(string='Разом', compute='_compute_amount_total')
    state = fields.Selection(
        [('draft', 'Чернетка'), ('done', 'Проведено')],
        string='Статус', default='draft', required=True, tracking=True, copy=False)

    @api.depends('line_ids.amount')
    def _compute_amount_total(self):
        for rec in self:
            rec.amount_total = sum(rec.line_ids.mapped('amount'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('l10n_ua.elevator.storage') or '/'
        return super().create(vals_list)

    def unlink(self):
        if any(rec.state == 'done' for rec in self):
            raise UserError(self.env._('Проведене нарахування зберігання не можна видалити.'))
        return super().unlink()

    def _end_of_day(self):
        return datetime.combine(self.date, time(23, 59, 59))

    def action_compute(self):
        Tariff = self.env['l10n_ua.elevator.tariff']
        for rec in self:
            if rec.state != 'draft':
                continue
            rec.line_ids.unlink()
            at = rec._end_of_day()
            move_lines = self.env['stock.move.line'].search([
                ('location_dest_id', 'child_of', rec.location_id.id),
                ('state', '=', 'done'),
                ('date', '<=', at),
                ('company_id', '=', rec.company_id.id),
                ('lot_id', '!=', False),
                ('product_id.l10n_ua_is_grain', '=', True),
            ])
            lines = []
            for lot in move_lines.lot_id:
                qty = lot.product_id.with_context(
                    to_date=at, location=rec.location_id.id, lot_id=lot.id).qty_available
                if lot.product_id.uom_id.compare(qty, 0) <= 0:
                    continue
                tariff = Tariff._get_tariff('storage', lot.product_id, rec.date, rec.company_id)
                if not tariff:
                    continue
                lines.append({
                    'storage_id': rec.id,
                    'lot_id': lot.id,
                    'quantity': qty,
                    'tariff_id': tariff.id,
                    'rate': tariff.rate,
                    'amount': rec.currency_id.round(qty * tariff.rate * rec.months),
                })
            self.env['l10n_ua.elevator.storage.line'].create(lines)
        return True

    def action_done(self):
        for rec in self:
            if rec.state != 'draft':
                continue
            if not rec.line_ids:
                rec.action_compute()
            if not rec.line_ids:
                raise UserError(self.env._('На дату нарахування в елеваторі немає залишків зерна.'))
            rec._post()
        return True

    def _post(self):
        self.ensure_one()
        at = self._end_of_day()
        ProductValue = self.env['product.value'].sudo()
        for line in self.line_ids:
            lot = line.lot_id
            lot_qty = lot.product_id.with_context(to_date=at, lot_id=lot.id).qty_available
            if lot.product_id.uom_id.compare(lot_qty, 0) <= 0:
                continue
            total_value = lot.product_id._run_avco(at_date=at, lot=lot)[1]
            new_price = (total_value + line.amount) / lot_qty
            ProductValue.create({
                'product_id': lot.product_id.id,
                'lot_id': lot.id,
                'value': new_price,
                'date': at,
                'company_id': self.company_id.id,
                'description': self.env._(
                    'Зберігання %(doc)s: +%(amount)s', doc=self.name,
                    amount=self.currency_id.format(line.amount)),
            })
            self.env['l10n_ua.elevator.cost'].create({
                'date': self.date,
                'operation': 'storage',
                'tariff_id': line.tariff_id.id,
                'basis_qty': line.quantity * self.months,
                'rate': line.rate,
                'amount': line.amount,
                'lot_id': lot.id,
                'storage_id': self.id,
                'company_id': self.company_id.id,
            })
            lot._update_standard_price()
        self.state = 'done'


class ElevatorStorageLine(models.Model):
    _name = 'l10n_ua.elevator.storage.line'
    _description = 'Зберігання: партія'

    storage_id = fields.Many2one('l10n_ua.elevator.storage', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='storage_id.company_id', store=True)
    currency_id = fields.Many2one(related='storage_id.currency_id')
    lot_id = fields.Many2one('stock.lot', string='Партія', required=True)
    product_id = fields.Many2one(related='lot_id.product_id', string='Культура')
    harvest_year = fields.Integer(related='lot_id.l10n_ua_harvest_year', string='Рік урожаю')
    partner_id = fields.Many2one(related='lot_id.l10n_ua_supplier_id', string='Постачальник')
    quantity = fields.Float(string='Залишок, т', digits=(16, 3))
    tariff_id = fields.Many2one('l10n_ua.elevator.tariff', string='Тариф')
    rate = fields.Monetary(string='Ставка')
    amount = fields.Monetary(string='Сума')
