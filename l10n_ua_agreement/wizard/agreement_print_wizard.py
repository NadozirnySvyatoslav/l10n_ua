from lxml import html as lhtml

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..tools.html_docx import html_to_docx

DOCUMENTS = {
    'agreement': 'l10n_ua_agreement.action_report_agreement',
    'act': 'l10n_ua_agreement.action_report_agreement_act',
}


class L10nUaAgreementPrintWizard(models.TransientModel):
    """Друк договору: документ (договір / акт) і формат (PDF / DOCX для Word)."""
    _name = 'l10n_ua.agreement.print.wizard'
    _description = 'Print Agreement'

    agreement_ids = fields.Many2many('l10n_ua.agreement', string='Agreements', required=True)
    document = fields.Selection(
        [('agreement', 'Agreement'), ('act', 'Service Act')],
        string='Document', required=True, default='agreement')
    file_format = fields.Selection(
        [('pdf', 'PDF'), ('docx', 'Word (DOCX)')],
        string='Format', required=True, default='pdf',
        help='PDF — to print or sign as is; DOCX — to edit in Word or LibreOffice.')
    has_text = fields.Boolean(compute='_compute_has_text')

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if 'agreement_ids' in fields_list and not res.get('agreement_ids'):
            ctx = self.env.context
            if ctx.get('active_model') == 'l10n_ua.agreement':
                ids = ctx.get('active_ids') or [ctx.get('active_id')]
                res['agreement_ids'] = [fields.Command.set([i for i in ids if i])]
        return res

    @api.depends('agreement_ids.content')
    def _compute_has_text(self):
        for wizard in self:
            wizard.has_text = all(a.content for a in wizard.agreement_ids)

    def _report(self):
        return self.env.ref(DOCUMENTS[self.document])

    def action_print(self):
        self.ensure_one()
        if not self.agreement_ids:
            raise UserError(_('Select at least one agreement.'))
        if self.file_format == 'pdf':
            return self._report().report_action(self.agreement_ids)
        return {
            'type': 'ir.actions.act_url',
            'url': '/l10n_ua_agreement/docx/%s/%s' % (
                self.document, ','.join(str(i) for i in self.agreement_ids.ids)),
            'target': 'download',
        }

    # --- DOCX ---
    @api.model
    def _render_docx(self, document, agreements):
        """DOCX із того самого QWeb, що й PDF: кожен div.article — документ із
        нової сторінки. Повертає (байти, ім'я файлу)."""
        if document not in DOCUMENTS:
            raise UserError(_('Unknown document: %s', document))
        agreements.check_access('read')
        report = self.env.ref(DOCUMENTS[document])
        html, _fmt = report._render_qweb_html(report.id, agreements.ids)
        root = lhtml.fromstring(html)
        fragments = [
            lhtml.tostring(node, encoding='unicode')
            for node in root.xpath("//div[contains(concat(' ', normalize-space(@class), ' '), ' article ')]")
        ]
        title = ', '.join(a.code or a.name or '' for a in agreements)
        data = html_to_docx(fragments, title=title)
        suffix = '-act' if document == 'act' else ''
        base = agreements.code if len(agreements) == 1 and agreements.code else 'agreements'
        filename = '%s%s.docx' % (base.replace('/', '-'), suffix)
        return data, filename
