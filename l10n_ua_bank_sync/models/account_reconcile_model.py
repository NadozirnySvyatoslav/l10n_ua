import re

from odoo import api, fields, models
from odoo.tools import float_compare


class AccountReconcileModel(models.Model):
    """Правило кор. рахунку для рядків виписки.

    У Community модель звірки є (меню «Моделі звірки»), але ніщо її не
    застосовує: вікно звірки, яке підставляє рахунок, є лише в Enterprise.
    Тут правило заповнює `l10n_ua_counterpart_account_id` рядка виписки
    рахунком першого рядка моделі — так повторювані операції (комісія банку,
    фінансова допомога, відсотки) рознесено без ручного вибору рахунку.
    """
    _inherit = 'account.reconcile.model'

    l10n_ua_match_direction = fields.Selection(
        selection=[
            ('both', 'Incoming and outgoing'),
            ('in', 'Incoming only'),
            ('out', 'Outgoing only'),
        ],
        string='Direction',
        default='both',
        required=True,
        help='Застосовувати правило лише до надходжень, лише до списань або до всіх рухів.')

    @api.model
    def _l10n_ua_counterpart_rules(self, company):
        """Правила, які можна застосувати автоматично.

        Лише з умовою (призначення, контрагент або сума): моделі без умов —
        як стандартна «Internal Transfers» з плану рахунків — це кнопки для
        ручного вибору, і автоматично вони підійшли б під кожен рядок.
        """
        rules = self.search([
            ('company_id', '=', company.id),
            ('rule_type', '=', 'reco_model'),
            ('line_ids.account_id', '!=', False),
        ], order='sequence, id')
        return rules.filtered(lambda r: (r.match_label and r.match_label_param)
                              or r.match_partner_ids or r.match_amount)

    def _l10n_ua_matches(self, st_line):
        """Чи підходить рядок виписки під умови правила."""
        self.ensure_one()
        if self.match_journal_ids and st_line.journal_id not in self.match_journal_ids:
            return False
        if self.l10n_ua_match_direction == 'in' and st_line.amount <= 0:
            return False
        if self.l10n_ua_match_direction == 'out' and st_line.amount >= 0:
            return False
        if self.match_partner_ids and st_line.partner_id not in self.match_partner_ids:
            return False
        if self.match_amount:
            amount = abs(st_line.amount)
            digits = st_line.currency_id.decimal_places
            # як у формі ядра: «менше» — межа в match_amount_max, «більше» — в min
            if self.match_amount in ('lower', 'between') and float_compare(
                    amount, self.match_amount_max, precision_digits=digits) > 0:
                return False
            if self.match_amount in ('greater', 'between') and float_compare(
                    amount, self.match_amount_min, precision_digits=digits) < 0:
                return False
        if self.match_label and self.match_label_param:
            label = ' '.join(filter(None, [
                st_line.payment_ref, st_line.narration and str(st_line.narration),
                st_line.ref])).casefold()
            param = self.match_label_param.casefold()
            if self.match_label == 'contains' and param not in label:
                return False
            if self.match_label == 'not_contains' and param in label:
                return False
            if self.match_label == 'match_regex' and not re.search(
                    self.match_label_param, label, re.IGNORECASE):
                return False
        return True
