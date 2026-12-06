import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Коди ДК 011-96 для стандартних одиниць Odoo (звірка — board/issue-799.md, #799).
# Без коду свідомо: «Pack of 6» (у ДК 011-96 нема «пакет із 6» — 2102/2110/2112 обирають
# за товаром) та імперські одиниці.
KSPOVO_CODES = {
    'uom.product_uom_unit': '2009',          # штука
    'uom.product_uom_dozen': '2136',         # дюжина (12 шт.)
    'uom.product_uom_kgm': '0301',           # кілограм
    'uom.product_uom_ton': '0306',           # тонна метрична
    'uom.product_uom_gram': '0303',          # грам
    'uom.product_uom_litre': '0138',         # літр
    'uom.product_uom_milliliter': '0144',    # мілілітр
    'uom.product_uom_millimeter': '0105',    # міліметр
    'uom.product_uom_cm': '0104',            # сантиметр
    'uom.product_uom_meter': '0101',         # метр
    'uom.product_uom_km': '0102',            # кілометр
    'uom.product_uom_square_meter': '0123',  # квадратний метр
    'uom.product_uom_cubic_meter': '0134',   # кубічний метр
    'uom.product_uom_hour': '0175',          # година
    'uom.product_uom_minute': '0176',        # хвилина
    'uom.product_uom_day': '0174',           # доба
    'uom.product_uom_kwh': '0415',           # кіловат-година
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
