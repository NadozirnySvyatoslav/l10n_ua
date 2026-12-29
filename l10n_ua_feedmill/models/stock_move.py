from odoo import api, fields, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    l10n_ua_standard_qty = fields.Float(
        string='За рецептурою', digits='Product Unit', compute='_compute_l10n_ua_norm', store=True,
        help='Кількість компонента за рецептурою на фактично вироблену продукцію.')
    l10n_ua_actual_qty = fields.Float(
        string='Фактично', digits='Product Unit', compute='_compute_l10n_ua_norm', store=True,
        help='Спожита кількість в одиниці виміру компонента: норма в рецептурі може бути в іншій одиниці.')
    l10n_ua_qty_deviation = fields.Float(
        string='Відхилення від рецептури', digits='Product Unit', compute='_compute_l10n_ua_norm', store=True)
    l10n_ua_deviation_pct = fields.Float(
        string='Відхилення, %', digits=(5, 2), compute='_compute_l10n_ua_norm', store=True, aggregator='avg')
    l10n_ua_within_norm = fields.Boolean(
        string='У межах норми втрат', compute='_compute_l10n_ua_norm', store=True)
    l10n_ua_plan_price = fields.Float(
        string='Планова ціна', digits='Product Price', compute='_compute_l10n_ua_norm', store=True,
        aggregator=None)
    l10n_ua_price_variance = fields.Monetary(
        string='Відхилення за ціною', currency_field='company_currency_id',
        compute='_compute_l10n_ua_norm', store=True,
        help='(Фактична вартість − планова ціна) × фактична кількість.')
    l10n_ua_usage_variance = fields.Monetary(
        string='Відхилення за нормою', currency_field='company_currency_id',
        compute='_compute_l10n_ua_norm', store=True,
        help='(Фактична кількість − за рецептурою) × планова ціна.')
    l10n_ua_mo_product_id = fields.Many2one(
        related='raw_material_production_id.product_id', store=True, string='Продукт виробництва')

    @api.depends('state', 'quantity', 'value', 'bom_line_id',
                 'raw_material_production_id.move_finished_ids.quantity',
                 'raw_material_production_id.move_finished_ids.state',
                 'raw_material_production_id.l10n_ua_cost_plan_id')
    def _compute_l10n_ua_norm(self):
        for move in self:
            mo = move.raw_material_production_id
            bl = move.bom_line_id
            if not mo or not bl:
                move.l10n_ua_standard_qty = move.l10n_ua_actual_qty = 0.0
                move.l10n_ua_qty_deviation = move.l10n_ua_deviation_pct = 0.0
                move.l10n_ua_plan_price = move.l10n_ua_price_variance = move.l10n_ua_usage_variance = 0.0
                move.l10n_ua_within_norm = False
                continue
            bom = bl.bom_id
            bom_qty = bom.product_uom_id._compute_quantity(bom.product_qty, mo.product_id.uom_id, round=False) or 1.0
            per_unit = bl.product_uom_id._compute_quantity(
                bl.product_qty, move.product_id.uom_id, round=False) / bom_qty
            produced = mo._l10n_ua_produced_qty() if mo.state == 'done' else \
                mo.product_uom_id._compute_quantity(mo.product_qty, mo.product_id.uom_id)
            standard = per_unit * produced
            actual = move.product_uom._compute_quantity(move.quantity, move.product_id.uom_id, round=False) \
                if move.state == 'done' else 0.0
            plan = mo.l10n_ua_cost_plan_id
            price = plan._price_map().get(move.product_id, move.product_id.standard_price) if plan \
                else move.product_id.standard_price
            move.l10n_ua_standard_qty = standard
            move.l10n_ua_actual_qty = actual
            move.l10n_ua_plan_price = price
            if move.state != 'done':
                move.l10n_ua_qty_deviation = move.l10n_ua_deviation_pct = 0.0
                move.l10n_ua_price_variance = move.l10n_ua_usage_variance = 0.0
                move.l10n_ua_within_norm = False
                continue
            deviation = actual - standard
            move.l10n_ua_qty_deviation = deviation
            move.l10n_ua_deviation_pct = 100.0 * deviation / standard if standard else 0.0
            move.l10n_ua_within_norm = move.l10n_ua_deviation_pct <= (bom.l10n_ua_loss_norm or 0.0) + 1e-9
            move.l10n_ua_price_variance = move.value - actual * price
            move.l10n_ua_usage_variance = deviation * price
