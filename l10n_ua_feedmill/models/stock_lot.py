from odoo import api, fields, models


class StockLot(models.Model):
    _inherit = 'stock.lot'

    l10n_ua_production_id = fields.Many2one(
        'mrp.production', string='Виробниче замовлення', compute='_compute_l10n_ua_production')
    l10n_ua_production_date = fields.Datetime(string='Дата виробництва', compute='_compute_l10n_ua_production')
    l10n_ua_bom_id = fields.Many2one('mrp.bom', string='Рецептура', compute='_compute_l10n_ua_production')
    l10n_ua_plan_unit_cost = fields.Float(
        string='Собівартість 1 т (планова)', digits='Product Price', compute='_compute_l10n_ua_production',
        help='Фактична сировина + переробка і елеватор за плановими ставками — так партія оцінена при виробництві.')
    l10n_ua_actual_unit_cost = fields.Float(
        string='Собівартість 1 т (фактична)', digits='Product Price', compute='_compute_l10n_ua_production',
        help='Після закриття місяця: з фактичними витратами переробки.')
    l10n_ua_cost_status = fields.Selection(
        [('planned', 'Планова (місяць не закрито)'), ('actual', 'Фактична (місяць закрито)')],
        string='Вид собівартості', compute='_compute_l10n_ua_production')
    l10n_ua_grain_lot_ids = fields.Many2many(
        'stock.lot', string='З партій зерна', compute='_compute_l10n_ua_production')
    l10n_ua_harvest_years = fields.Char(string='Урожаї сировини', compute='_compute_l10n_ua_production')
    l10n_ua_grain_supplier_ids = fields.Many2many(
        'res.partner', string='Постачальники зерна', compute='_compute_l10n_ua_production')

    def _compute_l10n_ua_production(self):
        Production = self.env['mrp.production']
        ClosingLine = self.env['l10n_ua.cost.closing.line']
        for lot in self:
            mo = Production.search([('lot_producing_ids', 'in', lot.id), ('state', '=', 'done')], limit=1) \
                if lot.id else Production
            lot.l10n_ua_production_id = mo
            lot.l10n_ua_production_date = mo.date_finished
            lot.l10n_ua_bom_id = mo.bom_id
            lot.l10n_ua_grain_lot_ids = mo.l10n_ua_grain_lot_ids
            lot.l10n_ua_harvest_years = mo.l10n_ua_harvest_years
            lot.l10n_ua_grain_supplier_ids = mo.l10n_ua_grain_lot_ids.l10n_ua_supplier_id
            lot.l10n_ua_plan_unit_cost = mo.l10n_ua_unit_cost if mo else 0.0
            closing_line = ClosingLine._for_production(mo) if mo else ClosingLine
            if closing_line:
                lot.l10n_ua_actual_unit_cost = mo.l10n_ua_unit_cost + closing_line.variance_unit
                lot.l10n_ua_cost_status = 'actual'
            else:
                lot.l10n_ua_actual_unit_cost = 0.0
                lot.l10n_ua_cost_status = 'planned' if mo else False

    def action_l10n_ua_open_supplier_trace(self):
        """Backward traceability: feed batch → grain batches → suppliers."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Сировина партії %s', self.name),
            'res_model': 'stock.lot',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.l10n_ua_grain_lot_ids.ids)],
        }
