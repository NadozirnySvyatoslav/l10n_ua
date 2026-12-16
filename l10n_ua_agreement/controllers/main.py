from odoo import http
from odoo.http import content_disposition, request

DOCX_MIME = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'


class AgreementDocxController(http.Controller):

    @http.route('/l10n_ua_agreement/docx/<string:document>/<string:ids>',
                type='http', auth='user', methods=['GET'])
    def agreement_docx(self, document, ids, **kwargs):
        try:
            record_ids = [int(i) for i in ids.split(',') if i]
        except ValueError:
            return request.not_found()
        agreements = request.env['l10n_ua.agreement'].browse(record_ids).exists()
        if not agreements:
            return request.not_found()
        data, filename = request.env['l10n_ua.agreement.print.wizard']._render_docx(
            document, agreements)
        return request.make_response(data, headers=[
            ('Content-Type', DOCX_MIME),
            ('Content-Length', len(data)),
            ('Content-Disposition', content_disposition(filename)),
        ])
