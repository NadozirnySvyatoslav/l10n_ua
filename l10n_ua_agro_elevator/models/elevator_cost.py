from odoo import fields, models

from .elevator_tariff import OPERATIONS


class ElevatorCost(models.Model):
    """One elevator charge that went into the value of a grain batch.

    Charges linked to a stock move are added to that move's value through
    `stock.move._get_value_from_extra` (same hook as landed costs), so they
    end up in the average cost of the batch. Storage is charged on the batch
    itself (`product.value` revaluation) and keeps `move_id` empty.
    """
    _name = 'l10n_ua.elevator.cost'
    _description = 'Витрата елеватора у вартості партії'
    _order = 'date desc, id desc'
    _check_company_auto = True

    date = fields.Date(string='Дата', required=True)
    operation = fields.Selection(OPERATIONS, string='Операція', required=True)
    tariff_id = fields.Many2one('l10n_ua.elevator.tariff', string='Тариф')
    lot_id = fields.Many2one('stock.lot', string='Партія', required=True, index=True, ondelete='cascade')
    product_id = fields.Many2one(related='lot_id.product_id', store=True, string='Товар')
    partner_id = fields.Many2one(related='lot_id.l10n_ua_supplier_id', store=True, string='Постачальник')
    harvest_year = fields.Integer(related='lot_id.l10n_ua_harvest_year', store=True, string='Рік урожаю')
    basis_qty = fields.Float(string='База', digits=(16, 3), help='Тонни, тонно-відсотки або тонно-місяці.')
    rate = fields.Monetary(string='Ставка')
    amount = fields.Monetary(string='Сума', required=True)
    move_id = fields.Many2one('stock.move', string='Переміщення', index=True, ondelete='set null')
    receipt_id = fields.Many2one('l10n_ua.elevator.receipt', string='Приймання', ondelete='cascade')
    processing_id = fields.Many2one('l10n_ua.elevator.processing', string='Доробка', ondelete='cascade')
    storage_id = fields.Many2one('l10n_ua.elevator.storage', string='Зберігання', ondelete='cascade')
    company_id = fields.Many2one(
        'res.company', string='Компанія', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
