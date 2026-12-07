from odoo import api, fields, models

OPERATIONS = [
    ('delivery', 'Доставка від поля'),
    ('acceptance', 'Приймання (зважування, розвантаження)'),
    ('laboratory', 'Лабораторний аналіз'),
    ('cleaning', 'Очищення'),
    ('drying', 'Сушіння'),
    ('storage', 'Зберігання'),
    ('shipment', 'Відвантаження у виробництво'),
]

BASES = [
    ('ton', 'грн/т фізичної ваги'),
    ('ton_percent', 'грн за тонно-відсоток знятої вологи'),
    ('ton_month', 'грн/т на місяць'),
]

DEFAULT_BASIS = {
    'drying': 'ton_percent',
    'storage': 'ton_month',
}


class ElevatorTariff(models.Model):
    _name = 'l10n_ua.elevator.tariff'
    _description = 'Тариф елеватора'
    _order = 'operation, date_from desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Назва', compute='_compute_name', store=True, readonly=False)
    operation = fields.Selection(OPERATIONS, string='Операція', required=True)
    basis = fields.Selection(
        BASES, string='База', required=True,
        compute='_compute_basis', store=True, readonly=False, precompute=True)
    rate = fields.Monetary(string='Ставка', required=True)
    date_from = fields.Date(string='Діє з', required=True, default=fields.Date.context_today)
    product_ids = fields.Many2many(
        'product.product', string='Товари',
        help='Порожньо — тариф діє для всього зерна.')
    company_id = fields.Many2one(
        'res.company', string='Компанія', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    active = fields.Boolean(default=True)
    note = fields.Char(string='Застосування')

    @api.depends('operation')
    def _compute_name(self):
        labels = dict(OPERATIONS)
        for tariff in self:
            if not tariff.name:
                tariff.name = labels.get(tariff.operation)

    @api.depends('operation')
    def _compute_basis(self):
        for tariff in self:
            tariff.basis = DEFAULT_BASIS.get(tariff.operation, 'ton')

    @api.model
    def _get_tariff(self, operation, product, date, company=None):
        """Latest active tariff for the operation on the date; product-specific
        tariffs win over the general ones."""
        company = company or self.env.company
        tariffs = self.search([
            ('operation', '=', operation),
            ('company_id', '=', company.id),
            ('date_from', '<=', date),
        ], order='date_from desc, id desc')
        specific = tariffs.filtered(lambda t: product in t.product_ids)
        return (specific or tariffs.filtered(lambda t: not t.product_ids))[:1]
