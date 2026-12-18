from odoo import api, fields, models


class L10nUaBankProfile(models.Model):
    """Профіль банку: які канали обміну банк підтримує і з якими параметрами.

    ADR 0017 (#755). Ядро знає лише банк (за МФО) і прапорці каналів.
    Параметри каналу додає модуль каналу через _inherit профілю:
    l10n_ua_bank_text — формат файлу, модуль Open Banking — адреси й ліміти API.
    Секрети, сертифікати й згода живуть лише в конфігу рахунку, ніколи тут.
    Властивості банку спільні для всіх компаній, тому company_id немає.
    """
    _name = 'l10n_ua.bank.profile'
    _description = 'Bank Profile'
    _order = 'sequence, name'

    name = fields.Char(string='Name', required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    bank_id = fields.Many2one(
        'l10n_ua.bank', string='Bank', required=True, ondelete='restrict',
        index=True, help='Банк із довідника за МФО.')
    mfo = fields.Char(related='bank_id.mfo', string='MFO')
    channel_file = fields.Boolean(
        string='File from Client-Bank',
        help='Банк віддає виписку файлом з клієнт-банку.')
    channel_api = fields.Boolean(
        string='API (Open Banking)',
        help='Банк віддає виписку через API.')

    @api.model
    def _l10n_ua_profile_for_journal(self, journal):
        """Профіль банку журналу за МФО з IBAN рахунку, або порожній набір."""
        bank = journal.bank_account_id.l10n_ua_bank_id
        if not bank:
            return self.browse()
        return self.search([('bank_id', '=', bank.id)], limit=1)

    def _l10n_ua_channels(self):
        """Список каналів, які підтримує профіль."""
        self.ensure_one()
        channels = []
        if self.channel_file:
            channels.append('file')
        if self.channel_api:
            channels.append('api')
        return channels
