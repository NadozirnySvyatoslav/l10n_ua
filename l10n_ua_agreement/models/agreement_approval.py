from odoo import fields, models


class L10nUaAgreementApproval(models.Model):
    """Віза на договорі: один крок маршруту погодження."""
    _name = 'l10n_ua.agreement.approval'
    _description = 'Agreement Approval'
    _order = 'sequence, id'

    agreement_id = fields.Many2one(
        'l10n_ua.agreement', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Step', required=True)
    user_id = fields.Many2one('res.users', string='Approver')
    group_id = fields.Many2one('res.groups', string='Approver Group')
    state = fields.Selection(
        [
            ('waiting', 'Waiting'),
            ('pending', 'To Approve'),
            ('approved', 'Approved'),
            ('rejected', 'Rejected'),
        ],
        string='Status', required=True, default='waiting',
    )
    done_by_id = fields.Many2one('res.users', string='Decided by', readonly=True)
    done_on = fields.Datetime(string='Decided on', readonly=True)
    comment = fields.Text()

    def _user_can_decide(self, user):
        self.ensure_one()
        if self.user_id:
            return self.user_id == user
        return bool(self.group_id) and self.group_id in user.all_group_ids

    def _approvers(self):
        """Користувачі, яким ставиться активність «Погодити»."""
        self.ensure_one()
        if self.user_id:
            return self.user_id
        return self.group_id.all_user_ids.filtered(lambda u: not u.share)[:5]
