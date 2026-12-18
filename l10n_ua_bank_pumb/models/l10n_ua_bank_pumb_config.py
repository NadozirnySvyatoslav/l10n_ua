from odoo import fields, models, _
from odoo.exceptions import UserError


class L10nUaBankSyncConfig(models.Model):
    """ПУМБ після #755 (ADR 0017): логіка — у l10n_ua_bank_openbanking.

    Рахунок ПУМБ — це provider='openbanking', канал «API» і профіль
    bank_profile_pumb. Значення 'pumb' лишається в selection як застаріле до
    наступної мажорної версії: якщо міграція 20.0.2.0.0 якогось конфігу не
    перенесла, ondelete не скине його в manual, а користувач побачить, що
    робити.
    """
    _inherit = 'l10n_ua.bank.sync.config'

    provider = fields.Selection(
        selection_add=[('pumb', 'PUMB (legacy)')],
        ondelete={'pumb': 'set default'},
    )

    def _pumb_legacy_error(self):
        return UserError(_(
            'Provider "PUMB (legacy)" is no longer used. Choose the bank '
            'profile "ПУМБ" and the channel "API (Open Banking)" on this '
            'account, then check the certificate and the consent.'))

    def _fetch_from_bank(self, date_from, date_to):
        if self.provider == 'pumb':
            raise self._pumb_legacy_error()
        return super()._fetch_from_bank(date_from, date_to)

    def _parse_transactions(self, raw_data):
        if self.provider == 'pumb':
            raise self._pumb_legacy_error()
        return super()._parse_transactions(raw_data)
