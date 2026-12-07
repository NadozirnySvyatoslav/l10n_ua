from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    l10n_ua_is_grain = fields.Boolean(
        string='Зерно (елеватор)',
        help='Товар приймається на елеватор: вологість, смітна домішка, рік урожаю, доробка.')
    l10n_ua_lot_quality_check = fields.Boolean(
        string='Лабораторний контроль партій',
        help='Нова партія цього товару створюється зі статусом якості «Очікує аналізу»: '
             'її не можна зарезервувати, відвантажити чи передати у виробництво, '
             'доки лабораторія не схвалить.')
