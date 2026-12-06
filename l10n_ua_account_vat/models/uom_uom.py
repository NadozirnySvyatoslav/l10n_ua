import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Коди ДК 011-96 для стандартних одиниць Odoo
KSPOVO_CODES = {
    'uom.product_uom_unit': '2009',
    'uom.product_uom_kgm': '0301',
    'uom.product_uom_ton': '0306',
    'uom.product_uom_gram': '0303',
    'uom.product_uom_litre': '0138',
}

# Формат коду — тип DGI4lz XSD ДПС: рівно 4 цифри з початковими нулями
KSPOVO_CODE_RE = r'\d{4}'


class UomUom(models.Model):
    _inherit = 'uom.uom'

    l10n_ua_kspovo_code = fields.Char(
        string='Код КСПОВО', size=4,
        help='Код одиниці виміру за Класифікатором систем позначень одиниць вимірювання та обліку '
             'ДК 011-96 — графа 4.1 податкової накладної. Рівно 4 цифри, напр.: шт 2009, кг 0301, '
             'т 0306, г 0303, л 0138.')

    @api.constrains('l10n_ua_kspovo_code')
    def _check_l10n_ua_kspovo_code(self):
        for uom in self:
            if uom.l10n_ua_kspovo_code and not re.fullmatch(KSPOVO_CODE_RE, uom.l10n_ua_kspovo_code):
                raise ValidationError(_('Код КСПОВО — 4 цифри за ДК 011-96 (одиниця «%s»).', uom.name))

    @api.model
    def _l10n_ua_fill_kspovo_codes(self):
        for xmlid, code in KSPOVO_CODES.items():
            uom = self.env.ref(xmlid, raise_if_not_found=False)
            if uom and not uom.l10n_ua_kspovo_code:
                uom.l10n_ua_kspovo_code = code
