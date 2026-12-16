from odoo import models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def _l10n_ua_payment_code(self):
        """Код отримувача для платіжки: ЄДРПОУ юрособи або РНОКПП фізособи."""
        self.ensure_one()
        partner = self.commercial_partner_id
        code = partner.company_registry or (partner.vat or '')
        code = code.upper().removeprefix('UA').strip()
        # 12 цифр у юрособи — це ІПН платника ПДВ, а не ЄДРПОУ: тоді краще
        # лишити порожнім, і перевірка платіжки попросить вказати ЄДРПОУ.
        if len(code) == 12 and partner.is_company and not partner.company_registry:
            return ''
        return code
