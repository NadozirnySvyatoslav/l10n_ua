from odoo import fields, models


class MrpBom(models.Model):
    _inherit = 'mrp.bom'

    l10n_ua_loss_norm = fields.Float(
        string='Норма технологічних втрат, %', digits=(5, 2),
        help='Допустиме перевищення фактичного споживання сировини над рецептурою.')
    l10n_ua_recipe_code = fields.Char(string='Номер рецептури')
