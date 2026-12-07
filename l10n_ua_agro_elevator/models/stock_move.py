from odoo import api, fields, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    l10n_ua_elevator_cost_ids = fields.One2many(
        'l10n_ua.elevator.cost', 'move_id', string='Витрати елеватора')
    l10n_ua_processing_id = fields.Many2one(
        'l10n_ua.elevator.processing', string='Доробка', index='btree_not_null', copy=False)
    l10n_ua_processing_role = fields.Selection(
        [('out', 'Зерно до доробки'), ('grain', 'Зерно після доробки'), ('waste', 'Відходи очищення')],
        string='Роль у доробці', copy=False)

    def _get_value_from_production(self, quantity, at_date=None):
        """Value of the grain coming back from cleaning / drying.

        The batch leaves the bin at its average cost (move "out") and comes
        back smaller: the grain carries the whole value of what went in,
        less the conditional value of the return waste; shrinkage only raises
        the cost per tonne. Processing charges are added on top through
        `_get_value_from_extra`.
        """
        self.ensure_one()
        processing = self.l10n_ua_processing_id
        if not processing or self.l10n_ua_processing_role not in ('grain', 'waste'):
            return super()._get_value_from_production(quantity, at_date=at_date)
        currency = self.company_currency_id
        if self.l10n_ua_processing_role == 'waste':
            value = currency.round(quantity * processing.waste_price)
            description = self.env._(
                '%(qty)s т відходів очищення × %(price)s (%(doc)s)',
                qty=quantity, price=currency.format(processing.waste_price), doc=processing.name)
        else:
            carried = sum(processing.move_ids.filtered(
                lambda m: m.l10n_ua_processing_role == 'out' and m.state == 'done').mapped('value'))
            waste = currency.round(processing.waste_qty * processing.waste_price) \
                if processing.waste_move_id else 0.0
            value = carried - waste
            description = self.env._(
                '%(carried)s вартість партії до доробки − %(waste)s відходи очищення (%(doc)s)',
                carried=currency.format(carried), waste=currency.format(waste), doc=processing.name)
        return {'value': value, 'quantity': quantity, 'description': description}

    def _get_value_from_extra(self, quantity, at_date=None):
        """Elevator charges (delivery, acceptance, laboratory, cleaning,
        drying) are part of the cost of the batch they were charged to."""
        data = super()._get_value_from_extra(quantity, at_date=at_date)
        costs = self.sudo().l10n_ua_elevator_cost_ids
        if at_date:
            costs = costs.filtered(lambda c: c.date <= fields.Date.to_date(at_date))
        if not costs:
            return data
        amount = sum(costs.mapped('amount'))
        data['value'] += amount
        labels = dict(costs._fields['operation']._description_selection(self.env))
        desc = self.env._('+ %(value)s витрати елеватора: %(items)s',
                          value=self.company_currency_id.format(amount),
                          items=', '.join(sorted({labels[c.operation] for c in costs})))
        data['description'] = '\n'.join(filter(None, [data.get('description'), desc]))
        return data

    def _l10n_ua_revalue(self):
        """Recompute the value of done incoming moves and the cost of their
        batches after elevator charges were added or changed."""
        moves = self.filtered(lambda m: m.state == 'done' and m.is_in)
        if moves:
            moves._set_value()

    @api.depends('l10n_ua_processing_id.name')
    def _compute_reference(self):
        super()._compute_reference()
        for move in self:
            if move.l10n_ua_processing_id:
                move.reference = move.l10n_ua_processing_id.name

    def _l10n_ua_set_date(self, date):
        """Put the document date on done moves and their lines: the average
        cost of a batch is computed in the order of its moves."""
        self.write({'date': date})
        self.move_line_ids.write({'date': date})
