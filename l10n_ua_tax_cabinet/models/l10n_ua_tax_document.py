"""Extension of tax document model with Tax Cabinet integration."""
import base64
import logging
import re

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .l10n_ua_tax_request import IMPORTED_REQUESTS, IMPORTED_RESPONSES

_logger = logging.getLogger(__name__)

# Сторінок кореспонденції за одну синхронізацію (по 20 документів).
MAX_CORRESPONDENCE_PAGES = 10

# Код форми в XML ДПС: схема в заголовку (F1419104.XSD) або поля DECLARHEAD.
SCHEMA_CODE_RE = re.compile(rb'noNamespaceSchemaLocation="([A-Z]\d{7})\.XSD"', re.I)
HEAD_FIELD_RE = re.compile(rb'<(C_DOC|C_DOC_SUB|C_DOC_VER)>\s*([^<\s]+)\s*</')


def doc_code_from_xml(xml_bytes):
    """Код форми (напр. ``F1419104``) з XML-файлу ДПС або None."""
    head = (xml_bytes or b'')[:4096]
    match = SCHEMA_CODE_RE.search(head)
    if match:
        return match.group(1).decode('ascii').upper()
    fields_ = {name.decode(): value.decode('ascii', 'ignore') for name, value in HEAD_FIELD_RE.findall(head)}
    if {'C_DOC', 'C_DOC_SUB', 'C_DOC_VER'} <= fields_.keys():
        return (fields_['C_DOC'] + fields_['C_DOC_SUB'] + fields_['C_DOC_VER'].zfill(2)).upper()
    return None


class L10nUaTaxDocumentCabinet(models.Model):
    """Extends tax document with Tax Cabinet (cabinet.tax.gov.ua) integration.

    Усі КЕП-операції йдуть через браузерний підпис (l10n_ua.dps.submit.mixin):
    ключ і пароль сервера не торкаються (#324). Сценарій діалогу — ``kep_mode``:

    * ``sign``       — CAdES/P7S підпис XML, зберігається в ``file_signed``;
    * ``submit``     — підпис + конверт на сертифікат ДПС і подання в кабінет;
    * ``redownload`` — лише підпис коду платника, щоб забрати файли з кабінету.
    """
    _name = 'l10n_ua.tax.document'
    _inherit = ['l10n_ua.tax.document', 'l10n_ua.dps.submit.mixin']

    # Source info
    source = fields.Selection(
        selection=[
            ('manual', 'Manual'),
            ('cabinet', 'Tax Cabinet'),
            ('medoc', 'M.E.Doc'),
            ('fredo', 'FREDO'),
        ],
        string='Source',
        default='manual',
    )
    external_id = fields.Char(
        string='Cabinet Document ID',
        help='Document ID in cabinet.tax.gov.ua',
        index=True,
    )
    sync_date = fields.Datetime(
        string='Sync Date',
        help='Date when document was synced from Tax Cabinet',
    )

    # Signed file for submission
    file_signed = fields.Binary(
        string='Signed File (P7S)',
        attachment=True,
        help='KEP-signed document ready for submission',
    )
    file_signed_name = fields.Char(
        string='Signed Filename',
    )

    # Override state to add 'signed' state
    state = fields.Selection(
        selection_add=[
            ('signed', 'Signed'),
        ],
        ondelete={'signed': 'set default'},
    )

    def action_sign_document(self):
        """Підписати XML документа КЕП у браузері (P7S зберігається в документі)."""
        self.ensure_one()
        if not self.file_xml:
            raise UserError(_("No XML file to sign"))
        self._dps_config()
        return self.action_kep_sign(mode='sign')

    def action_submit_to_cabinet(self):
        """Підписати, зашифрувати й подати документ до cabinet.tax.gov.ua."""
        self.ensure_one()
        return self.action_kep_submit()

    def action_redownload_files(self):
        """Повторно забрати PDF/XML з кабінету (браузер підписує код платника)."""
        self.ensure_one()

        if self.source != 'cabinet' or not self.external_id:
            raise UserError(_("Can only re-download documents synced from Tax Cabinet."))

        self._dps_config()
        return self.action_kep_sign(mode='redownload')

    def action_download_signed(self):
        """Download signed document."""
        self.ensure_one()
        if not self.file_signed:
            raise UserError(_("No signed file. Please sign the document first."))
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{self._name}/{self.id}/file_signed/{self.file_signed_name}?download=true',
            'target': 'new',
        }

    # ========== Контракт l10n_ua.dps.submit.mixin ==========

    def _kep_mode(self):
        return self.env.context.get('kep_mode') or 'submit'

    def _dps_document_b64(self):
        self.ensure_one()
        if not self.file_xml:
            raise UserError(_("No XML file to submit"))
        return self.file_xml.to_base64()

    def _dps_filename(self):
        return self._generate_filename()

    def _dps_on_submitted(self, receipt):
        self.write({
            'state': 'submitted',
            'status_message': receipt or _('Submitted successfully'),
        })

    def kep_prepare_signing(self):
        self.ensure_one()
        mode = self._kep_mode()
        if mode == 'submit':
            return super().kep_prepare_signing()

        config = self._dps_config()
        if mode == 'sign':
            return {
                'auth_subject': None,
                'submit_label': _('Зберегти підпис'),
                'documents': [{
                    'name': 'doc',
                    'data_b64': self._dps_document_b64(),
                    'format': 'cades',
                    'filename': self.file_xml_name or 'document.xml',
                }],
            }
        if mode == 'redownload':
            return {
                'auth_subject': config.taxpayer_code,
                'submit_label': _('Завантажити файли'),
                'documents': [],
            }
        raise UserError(_("Невідомий сценарій КЕП-підпису: %s") % mode)

    def kep_submit_signed(self, signed, auth_signature=None):
        self.ensure_one()
        mode = self._kep_mode()
        if mode == 'submit':
            return super().kep_submit_signed(signed, auth_signature)

        if mode == 'sign':
            self._store_signature(signed.get('doc'))
            return {'receipt': _('Документ підписано КЕП.')}
        if mode == 'redownload':
            downloaded = self._do_redownload_files(
                self._dps_config(), auth_signature=auth_signature)
            if downloaded:
                return {'receipt': _('Завантажено: %s') % ', '.join(downloaded)}
            return {'receipt': _('Файли не завантажено — деталі в журналі сервера.')}
        raise UserError(_("Невідомий сценарій КЕП-підпису: %s") % mode)

    def _store_signature(self, signature_b64):
        """Зберегти P7S, підписаний у браузері."""
        self.ensure_one()
        if not signature_b64:
            raise UserError(_("Signing failed - no signed content returned"))

        filename = self.file_xml_name or 'document.xml'
        signed_filename = filename.replace('.xml', '.p7s')
        if not signed_filename.endswith('.p7s'):
            signed_filename += '.p7s'

        # Keep it a base64 str: Odoo 20 refuses base64 `bytes` on a Binary
        # field (it cannot tell them from raw content) but still decodes a str.
        if isinstance(signature_b64, bytes):
            signature_b64 = signature_b64.decode('ascii')

        self.write({
            'file_signed': signature_b64,
            'file_signed_name': signed_filename,
            'state': 'signed',
        })

    def _do_redownload_files(self, config, *, auth_signature):
        """Re-download PDF and XML files from Tax Cabinet."""
        self.ensure_one()

        if not self.external_id:
            raise UserError(_("No external ID - cannot re-download."))

        doc_year = self.year or fields.Date.today().year
        external_id = self.external_id
        doc_type = 'reg_doc'

        downloaded = []

        try:
            xml_content = config._api_download_document_xml(
                doc_year, external_id, doc_type, auth_signature=auth_signature)
            if xml_content:
                self.write({
                    'file_xml': xml_content,
                    'file_xml_name': self.file_xml_name or f"{external_id}.xml",
                })
                downloaded.append('XML')
        except Exception as e:
            _logger.warning("Could not download XML for %s: %s", external_id, str(e))

        try:
            pdf_content = config._api_download_document_pdf(
                doc_year, external_id, doc_type, auth_signature=auth_signature)
            if pdf_content:
                self.write({
                    'file_pdf': pdf_content,
                    'file_pdf_name': self.file_pdf_name or f"{external_id}.pdf",
                })
                downloaded.append('PDF')
        except Exception as e:
            _logger.warning("Could not download PDF for %s: %s", external_id, str(e))

        return downloaded

    # ========== Sync methods ==========

    @api.model
    def _sync_reported_documents(self, config, year, month, *, auth_signature):
        """Sync reported documents from cabinet."""
        docs_data = config._api_get_document_list(year, month, auth_signature=auth_signature)
        return self._process_api_documents(
            config, docs_data, 'reg_doc', year, auth_signature=auth_signature)

    @api.model
    def _sync_incoming_documents(self, config, *, auth_signature):
        """Sync incoming correspondence from cabinet."""
        return self._sync_paged(
            config, config._api_get_incoming_documents, 'incoming', auth_signature)

    @api.model
    def _sync_sent_documents(self, config, *, auth_signature):
        """Sync sent correspondence from cabinet."""
        return self._sync_paged(config, config._api_get_sent_documents, 'sent', auth_signature)

    @api.model
    def _sync_paged(self, config, fetch, doc_type, auth_signature):
        """Кореспонденція віддається сторінками (з 0): найновіша — на першій."""
        count = 0
        for page in range(MAX_CORRESPONDENCE_PAGES):
            docs_data = fetch(page, auth_signature=auth_signature)
            count += self._process_api_documents(
                config, docs_data, doc_type, auth_signature=auth_signature)
            if not isinstance(docs_data, dict) or docs_data.get('last', True) \
                    or not docs_data.get('content'):
                break
        return count

    @api.model
    def _process_api_documents(self, config, docs_data, doc_type, year=None, *, auth_signature):
        """Process documents from API response."""
        if year is None:
            year = fields.Date.today().year

        created_count = 0

        if not docs_data:
            return created_count

        if isinstance(docs_data, dict):
            docs_data = docs_data.get('content', docs_data.get('items', docs_data.get('data', [])))

        for doc_item in docs_data:
            external_id = str(doc_item.get('codRegdoc') or doc_item.get('id', ''))
            if not external_id:
                continue

            existing = self.search([
                ('external_id', '=', external_id),
                ('source', '=', 'cabinet'),
            ], limit=1)

            if existing:
                _logger.debug("Document %s already synced", external_id)
                continue

            doc_vals = self._prepare_api_document_vals(config, doc_item, doc_type, year)
            doc = self.create(doc_vals)
            created_count += 1

            doc_year = doc_vals.get('year', year)

            if config.auto_download_xml and doc_type != 'sent':
                try:
                    xml_content = config._api_download_document_xml(
                        doc_year, external_id, doc_type, auth_signature=auth_signature)
                    if xml_content:
                        doc.write({
                            'file_xml': xml_content,
                            'file_xml_name': f"{external_id}.xml",
                        })
                        doc._retype_from_xml()
                except Exception as e:
                    _logger.warning("Could not download XML for %s: %s", external_id, str(e))

            if config.auto_download_pdf:
                try:
                    pdf_content = config._api_download_document_pdf(
                        doc_year, external_id, doc_type, auth_signature=auth_signature)
                    if pdf_content:
                        doc.write({
                            'file_pdf': pdf_content,
                            'file_pdf_name': f"{external_id}.pdf",
                        })
                except Exception as e:
                    _logger.warning("Could not download PDF for %s: %s", external_id, str(e))

            doc._l10n_ua_after_import()
            _logger.info("Synced tax document: %s", doc.name)

        return created_count

    def _l10n_ua_after_import(self):
        """Документ щойно потрапив у журнал (з кабінету чи завантажений вручну).

        Точка розширення для модулів форм: кожен розбирає XML своєї форми й
        заповнює власний облік (декларацію ЄП, ПДВ тощо). Перевизначайте з
        ``super()``; збій одного модуля не має зривати імпорт.
        """
        # Власні форми цього модуля: інформаційні запити до ДПС і відповіді на них.
        Request = self.env['l10n_ua.tax.request']
        codes = set(IMPORTED_REQUESTS) | set(IMPORTED_RESPONSES)
        for doc in self.filtered(lambda d: d.file_xml and d.document_type_id.code in codes):
            try:
                with self.env.cr.savepoint():
                    Request._import_from_tax_document(doc, doc.document_type_id.code)
            except Exception:  # noqa: BLE001 — збій розбору не має зривати імпорт документа
                _logger.exception("Не вдалося імпортувати запит до ДПС з %s", doc.display_name)
        return True

    def _retype_from_xml(self):
        """Тип «Інше» → справжній, за кодом форми в XML (F1419104.XSD тощо).

        Список кабінету не завжди дає код, що є в довіднику; сам XML — дає.
        """
        other = self.env.ref('l10n_ua_tax.tax_document_type_other', raise_if_not_found=False)
        Type = self.env['l10n_ua.tax.document.type']
        for doc in self.filtered(lambda d: d.file_xml and (not d.document_type_id or d.document_type_id == other)):
            code = doc_code_from_xml(bytes(doc.file_xml))
            doc_type = code and Type.search([('code', '=', code)], limit=1)
            if doc_type:
                doc.document_type_id = doc_type

    @api.model
    def _prepare_api_document_vals(self, config, doc_item, doc_type, year):
        """Prepare document values from API response."""
        doc_code = doc_item.get('doc') or doc_item.get('cdoc') or 'OTHER'

        doc_type_record = self.env['l10n_ua.tax.document.type'].search([
            ('code', '=', doc_code)
        ], limit=1)

        if not doc_type_record:
            # Тип уточнить XML документа (_retype_from_xml), якщо його завантажено.
            _logger.info("Tax Cabinet: unknown document code %r (%s)", doc_code,
                         doc_item.get('docName') or doc_item.get('name'))
            doc_type_record = self.env.ref(
                'l10n_ua_tax.tax_document_type_other',
                raise_if_not_found=False
            ) or self.env['l10n_ua.tax.document.type'].search([], limit=1)

        doc_date_str = doc_item.get('dget') or doc_item.get('dateIn') or doc_item.get('dateOut')
        doc_date = fields.Date.today()
        if doc_date_str:
            try:
                doc_date = fields.Date.from_string(doc_date_str[:10])
            except Exception:
                pass

        external_id = str(doc_item.get('codRegdoc') or doc_item.get('id', ''))
        doc_name = doc_item.get('docName') or doc_item.get('name') or f'Document {external_id}'
        reg_num = str(doc_item.get('nreg') or doc_item.get('text') or '')

        return {
            'name': doc_name,
            'document_type_id': doc_type_record.id if doc_type_record else False,
            'document_number': reg_num,
            'document_date': doc_date,
            'year': doc_item.get('periodYear', year),
            'period': str(doc_item.get('periodMonth', '')).zfill(2) if doc_item.get('periodMonth') else False,
            'company_id': config.company_id.id,
            'taxpayer_code': config.taxpayer_code,
            'source': 'cabinet',
            'external_id': external_id,
            'sync_date': fields.Datetime.now(),
            'state': 'accepted',
        }
