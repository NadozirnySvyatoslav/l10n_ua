from odoo import fields, models, tools
from odoo.tools import SQL

BUCKETS = [
    ('current', 'Поточна (не настав строк)'),
    ('1_30', '1–30 днів'),
    ('31_60', '31–60 днів'),
    ('over_60', 'Понад 60 днів'),
]


class ReceivableAging(models.Model):
    """Open customer receivables by term, one row per open document line,
    so every figure opens its source document."""
    _name = 'l10n_ua.receivable.aging'
    _description = 'Дебіторська заборгованість за термінами'
    _auto = False
    _order = 'date_maturity, id'

    partner_id = fields.Many2one('res.partner', string='Клієнт', readonly=True)
    customer_group_id = fields.Many2one('l10n_ua.customer.group', string='Група клієнтів', readonly=True)
    is_holding = fields.Boolean(string='Холдинг', readonly=True)
    move_id = fields.Many2one('account.move', string='Документ', readonly=True)
    move_line_id = fields.Many2one('account.move.line', string='Рядок', readonly=True)
    date = fields.Date(string='Дата документа', readonly=True)
    date_maturity = fields.Date(string='Строк оплати', readonly=True)
    days_overdue = fields.Integer(string='Днів прострочки', readonly=True, aggregator='max')
    bucket = fields.Selection(BUCKETS, string='Термін', readonly=True)
    amount_residual = fields.Monetary(string='Заборгованість', readonly=True)
    amount_current = fields.Monetary(string='Поточна', readonly=True)
    amount_1_30 = fields.Monetary(string='1–30', readonly=True)
    amount_31_60 = fields.Monetary(string='31–60', readonly=True)
    amount_over_60 = fields.Monetary(string='Понад 60', readonly=True)
    amount_overdue = fields.Monetary(string='Прострочено', readonly=True)
    company_id = fields.Many2one('res.company', string='Компанія', readonly=True)
    currency_id = fields.Many2one('res.currency', string='Валюта', readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(SQL("""
            CREATE OR REPLACE VIEW %s AS (
                WITH lines AS (
                    SELECT aml.id,
                           aml.id AS move_line_id,
                           COALESCE(p.commercial_partner_id, aml.partner_id) AS partner_id,
                           aml.move_id,
                           aml.date,
                           COALESCE(aml.date_maturity, aml.date) AS date_maturity,
                           GREATEST(0, CURRENT_DATE - COALESCE(aml.date_maturity, aml.date)) AS days_overdue,
                           aml.amount_residual,
                           aml.company_id,
                           aml.company_currency_id AS currency_id
                      FROM account_move_line aml
                      JOIN account_account acc ON acc.id = aml.account_id
                      LEFT JOIN res_partner p ON p.id = aml.partner_id
                     WHERE acc.account_type = 'asset_receivable'
                       -- customer debts only: the allowance (38x is a receivable
                       -- account in the chart) carries no partner
                       AND aml.partner_id IS NOT NULL
                       AND aml.parent_state = 'posted'
                       AND aml.reconciled IS NOT TRUE
                       AND aml.amount_residual != 0
                )
                SELECT l.*,
                       cp.l10n_ua_customer_group_id AS customer_group_id,
                       COALESCE(g.is_holding, FALSE) AS is_holding,
                       CASE WHEN l.days_overdue = 0 THEN 'current'
                            WHEN l.days_overdue <= 30 THEN '1_30'
                            WHEN l.days_overdue <= 60 THEN '31_60'
                            ELSE 'over_60' END AS bucket,
                       CASE WHEN l.days_overdue = 0 THEN l.amount_residual ELSE 0 END AS amount_current,
                       CASE WHEN l.days_overdue BETWEEN 1 AND 30 THEN l.amount_residual ELSE 0 END AS amount_1_30,
                       CASE WHEN l.days_overdue BETWEEN 31 AND 60 THEN l.amount_residual ELSE 0 END AS amount_31_60,
                       CASE WHEN l.days_overdue > 60 THEN l.amount_residual ELSE 0 END AS amount_over_60,
                       CASE WHEN l.days_overdue > 0 THEN l.amount_residual ELSE 0 END AS amount_overdue
                  FROM lines l
                  LEFT JOIN res_partner cp ON cp.id = l.partner_id
                  LEFT JOIN l10n_ua_customer_group g ON g.id = cp.l10n_ua_customer_group_id
            )
        """, SQL.identifier(self._table)))

    def action_open_document(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': self.move_id.id,
            'view_mode': 'form',
        }
