"""HTML → DOCX без зовнішніх бібліотек.

Друковані форми договору — QWeb-HTML. Для редагування у Word той самий HTML
перекладається в WordprocessingML: абзаци, заголовки, списки, таблиці, жирний /
курсив / підкреслення, вирівнювання й відступ першого рядка. Цього вистачає
для тексту договору й акта; решта розмітки (кольори, класи bootstrap) у Word
не потрібна.

python-docx у venv серверів немає, а DOCX — це zip із кількох XML, тож пишемо
їх напряму.
"""
import io
import re
import zipfile
from xml.sax.saxutils import escape

from lxml import html as lhtml

# A4 і поля за ДСТУ 4163: ліве 25 мм, праве 15, верх і низ 20 (у twips).
PAGE_W, PAGE_H = 11906, 16838
MARGIN_TOP = MARGIN_BOTTOM = 1134
MARGIN_LEFT, MARGIN_RIGHT = 1418, 850
TEXT_WIDTH = PAGE_W - MARGIN_LEFT - MARGIN_RIGHT

BLOCK_TAGS = {
    'p', 'div', 'section', 'article', 'header', 'footer', 'blockquote',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li', 'table', 'hr', 'main',
}
SKIP_TAGS = {'style', 'script', 'head', 'title', 'meta', 'link'}
HEADING_SIZES = {'h1': 32, 'h2': 28, 'h3': 26, 'h4': 24, 'h5': 24, 'h6': 24}
ALIGN = {'left': 'left', 'right': 'right', 'center': 'center', 'justify': 'both'}
WS = re.compile(r'\s+')


def _style(el):
    out = {}
    for part in (el.get('style') or '').split(';'):
        if ':' in part:
            key, value = part.split(':', 1)
            out[key.strip().lower()] = value.strip().lower()
    return out


def _length_twips(value):
    """1.25cm / 12mm / 18pt / 24px → twips (для відступу першого рядка)."""
    match = re.match(r'([\d.]+)\s*(cm|mm|pt|px|in)?', value or '')
    if not match:
        return 0
    number, unit = float(match.group(1)), match.group(2) or 'px'
    factor = {'cm': 567, 'mm': 56.7, 'pt': 20, 'px': 15, 'in': 1440}[unit]
    return int(number * factor)


class _Paragraph:
    def __init__(self, ctx):
        self.ctx = ctx
        self.runs = []

    def add_text(self, text, fmt):
        if not text:
            return
        text = WS.sub(' ', text)
        if not self.runs or self.runs[-1][0] == 'br':
            text = text.lstrip()
        if text:
            self.runs.append(('t', text, dict(fmt)))

    def add_break(self):
        self.runs.append(('br', None, None))

    def has_content(self):
        return any(kind == 't' and value.strip() for kind, value, _f in self.runs)

    def xml(self):
        # Прибрати хвостові пробіли та розриви рядка в кінці абзацу.
        runs = list(self.runs)
        while runs and (runs[-1][0] == 'br' or not runs[-1][1].strip()):
            runs.pop()
        if runs and runs[-1][0] == 't':
            runs[-1] = ('t', runs[-1][1].rstrip(), runs[-1][2])
        ctx = self.ctx
        ppr = []
        if ctx.get('keep_next'):
            ppr.append('<w:keepNext/>')
        after = ctx.get('space_after', 120)
        before = ctx.get('space_before', 0)
        ppr.append(f'<w:spacing w:before="{before}" w:after="{after}"/>')
        indent = []
        if ctx.get('left'):
            indent.append(f'w:left="{ctx["left"]}"')
        if ctx.get('hanging'):
            indent.append(f'w:hanging="{ctx["hanging"]}"')
        elif ctx.get('first_line'):
            indent.append(f'w:firstLine="{ctx["first_line"]}"')
        if indent:
            ppr.append(f'<w:ind {" ".join(indent)}/>')
        if ctx.get('align'):
            ppr.append(f'<w:jc w:val="{ctx["align"]}"/>')
        body = []
        prefix = ctx.get('prefix')
        if prefix:
            body.append(_run(prefix + '\t' if ctx.get('hanging') else prefix, {}, ctx))
        for kind, value, fmt in runs:
            if kind == 'br':
                body.append('<w:r><w:br/></w:r>')
            else:
                body.append(_run(value, fmt, ctx))
        return f'<w:p><w:pPr>{"".join(ppr)}</w:pPr>{"".join(body)}</w:p>'


def _run(text, fmt, ctx):
    rpr = []
    if fmt.get('b') or ctx.get('bold'):
        rpr.append('<w:b/>')
    if fmt.get('i'):
        rpr.append('<w:i/>')
    if fmt.get('u'):
        rpr.append('<w:u w:val="single"/>')
    if ctx.get('size'):
        rpr.append(f'<w:sz w:val="{ctx["size"]}"/>')
    rpr_xml = f'<w:rPr>{"".join(rpr)}</w:rPr>' if rpr else ''
    return f'<w:r>{rpr_xml}<w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


class _Converter:
    def __init__(self):
        self.out = []

    # --- блоки ---
    def blocks(self, el, ctx, fmt):
        """Вміст блокового елемента: текст і вбудовані теги — у поточний абзац,
        вкладені блоки — окремо."""
        para = _Paragraph(ctx)
        para.add_text(el.text, fmt)
        for child in el:
            if not isinstance(child.tag, str) or child.tag in SKIP_TAGS:
                para.add_text(child.tail, fmt)
                continue
            tag = child.tag.lower()
            if tag in BLOCK_TAGS:
                child_ctx = dict(ctx, prefix=None)
                if para.has_content():
                    self._flush(para)
                elif para.ctx.get('prefix'):
                    # <li><p>…</p></li>: маркер списку — першому вкладеному абзацу.
                    child_ctx['prefix'] = para.ctx['prefix']
                self.block(child, child_ctx, fmt)
                para = _Paragraph(dict(ctx, prefix=None))
            else:
                self.inline(child, para, fmt)
            para.add_text(child.tail, fmt)
        self._flush(para)

    def _flush(self, para):
        if para.has_content():
            self.out.append(para.xml())

    def block(self, el, ctx, fmt):
        tag = el.tag.lower()
        style = _style(el)
        ctx = dict(ctx)
        align = style.get('text-align') or (el.get('align') or '').lower()
        if align in ALIGN:
            ctx['align'] = ALIGN[align]
        if 'text-indent' in style:
            ctx['first_line'] = _length_twips(style['text-indent'])
        fmt = dict(fmt)
        if style.get('font-weight') in ('bold', '700', '600'):
            fmt['b'] = True
        if tag == 'table':
            self.table(el, ctx, fmt)
        elif tag == 'hr':
            self.out.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" '
                            'w:space="1" w:color="000000"/></w:pBdr></w:pPr></w:p>')
        elif tag in ('ul', 'ol'):
            number = int(el.get('start') or 1)
            for li in el:
                if not isinstance(li.tag, str) or li.tag.lower() != 'li':
                    continue
                prefix = f'{number}.' if tag == 'ol' else '•'
                number += 1
                left = ctx.get('left', 0) + 567
                self.blocks(li, dict(ctx, prefix=prefix, left=left, hanging=284,
                                     first_line=0, space_after=60), fmt)
        elif tag in HEADING_SIZES:
            heading = dict(ctx, bold=True, keep_next=True, size=HEADING_SIZES[tag],
                           first_line=0, space_before=240 if tag != 'h3' else 0)
            if tag in ('h3', 'h4') and 'align' not in heading:
                heading['align'] = 'center'
            self.blocks(el, heading, fmt)
        else:
            if tag == 'p' and 'align' not in ctx:
                ctx['align'] = 'both'
            self.blocks(el, ctx, fmt)

    def inline(self, el, para, fmt):
        tag = el.tag.lower()
        style = _style(el)
        fmt = dict(fmt)
        if tag in ('strong', 'b') or style.get('font-weight') in ('bold', '700', '600'):
            fmt['b'] = True
        if tag in ('em', 'i') or style.get('font-style') == 'italic':
            fmt['i'] = True
        if tag == 'u' or 'underline' in style.get('text-decoration', ''):
            fmt['u'] = True
        if tag == 'br':
            para.add_break()
            return
        para.add_text(el.text, fmt)
        for child in el:
            if isinstance(child.tag, str) and child.tag.lower() not in SKIP_TAGS:
                if child.tag.lower() in BLOCK_TAGS:
                    # Блок усередині вбудованого тегу — рідкість; беремо лише текст.
                    para.add_text(child.text_content(), fmt)
                else:
                    self.inline(child, para, fmt)
            para.add_text(child.tail, fmt)

    def table(self, el, ctx, fmt):
        rows = [row for row in el.iter('tr')]
        if not rows:
            return
        bordered = (
            any(k in (el.get('class') or '') for k in ('border', 'o_agr_grid'))
            or el.get('border') not in (None, '0')
            or any('border' in (cell.get('style') or '') for row in rows for cell in row)
        )
        ncols = max(sum(int(c.get('colspan') or 1) for c in row
                        if isinstance(c.tag, str) and c.tag.lower() in ('td', 'th'))
                    for row in rows) or 1
        # Ширини колонок — з першого рядка, де вони задані (style="width: N%").
        widths = [TEXT_WIDTH // ncols] * ncols
        for row in rows:
            cells = [c for c in row if isinstance(c.tag, str) and c.tag.lower() in ('td', 'th')]
            pcts = [re.match(r'([\d.]+)%', _style(c).get('width', '')) for c in cells]
            if len(cells) == ncols and all(pcts):
                widths = [int(TEXT_WIDTH * float(m.group(1)) / 100) for m in pcts]
                break
        border = ('<w:tblBorders>' + ''.join(
            f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
            for side in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'))
            + '</w:tblBorders>') if bordered else ''
        xml = [f'<w:tbl><w:tblPr><w:tblW w:w="{TEXT_WIDTH}" w:type="dxa"/>{border}'
               '<w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="85" w:type="dxa"/>'
               '<w:right w:w="85" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>']
        xml += [f'<w:gridCol w:w="{w}"/>' for w in widths]
        xml.append('</w:tblGrid>')
        for row in rows:
            xml.append('<w:tr><w:trPr><w:cantSplit/></w:trPr>')
            column = 0
            for cell in row:
                if not isinstance(cell.tag, str) or cell.tag.lower() not in ('td', 'th'):
                    continue
                span = int(cell.get('colspan') or 1)
                width = sum(widths[column:column + span]) or widths[-1]
                column += span
                cell_style = _style(cell)
                cell_ctx = dict(ctx, first_line=0, prefix=None, left=0, hanging=0, space_after=0)
                cell_ctx.pop('align', None)
                align = cell_style.get('text-align') or (cell.get('align') or '').lower()
                if align in ALIGN:
                    cell_ctx['align'] = ALIGN[align]
                elif 'text-end' in (cell.get('class') or ''):
                    cell_ctx['align'] = 'right'
                elif 'text-center' in (cell.get('class') or ''):
                    cell_ctx['align'] = 'center'
                cell_fmt = dict(fmt, b=True) if cell.tag.lower() == 'th' else fmt
                inner = _Converter()
                inner.blocks(cell, cell_ctx, cell_fmt)
                body = ''.join(inner.out) or '<w:p/>'
                span_xml = f'<w:gridSpan w:val="{span}"/>' if span > 1 else ''
                xml.append(f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{span_xml}'
                           f'</w:tcPr>{body}</w:tc>')
            xml.append('</w:tr>')
        xml.append('</w:tbl>')
        self.out.append(''.join(xml))
        # Word вимагає абзацу між таблицями, що йдуть одна за одною.
        self.out.append('<w:p><w:pPr><w:spacing w:before="0" w:after="0"/></w:pPr></w:p>')


CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/'
    'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/word/styles.xml" ContentType="application/'
    'vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
    '<Override PartName="/docProps/core.xml" ContentType="application/'
    'vnd.openxmlformats-package.core-properties+xml"/>'
    '</Types>'
)
ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/officeDocument" Target="word/document.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/'
    'relationships/metadata/core-properties" Target="docProps/core.xml"/>'
    '</Relationships>'
)
DOC_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
    'relationships/styles" Target="styles.xml"/>'
    '</Relationships>'
)
STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    '<w:docDefaults><w:rPrDefault><w:rPr>'
    '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="Times New Roman" '
    'w:cs="Times New Roman"/><w:sz w:val="24"/><w:szCs w:val="24"/><w:lang w:val="uk-UA"/>'
    '</w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>'
    '<w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault>'
    '</w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    '<w:qFormat/></w:style>'
    '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/>'
    '<w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/>'
    '<w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/>'
    '<w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
    '</w:styles>'
)


def html_to_docx(fragments, title=''):
    """Склеїти HTML-фрагменти (кожен — окремий документ, з нової сторінки) у DOCX."""
    if isinstance(fragments, str):
        fragments = [fragments]
    parts = []
    for index, fragment in enumerate(fragments):
        if index:
            parts.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        root = lhtml.fragment_fromstring(fragment or '<div/>', create_parent='div')
        converter = _Converter()
        converter.blocks(root, {}, {})
        parts.extend(converter.out)
    body = ''.join(parts) or '<w:p/>'
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{body}<w:sectPr><w:pgSz w:w="{PAGE_W}" w:h="{PAGE_H}"/>'
        f'<w:pgMar w:top="{MARGIN_TOP}" w:right="{MARGIN_RIGHT}" w:bottom="{MARGIN_BOTTOM}" '
        f'w:left="{MARGIN_LEFT}" w:header="709" w:footer="709" w:gutter="0"/>'
        '</w:sectPr></w:body></w:document>'
    )
    core = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
        'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:title>{escape(title or "")}</dc:title><dc:language>uk-UA</dc:language>'
        '</cp:coreProperties>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', CONTENT_TYPES)
        archive.writestr('_rels/.rels', ROOT_RELS)
        archive.writestr('word/_rels/document.xml.rels', DOC_RELS)
        archive.writestr('word/document.xml', document)
        archive.writestr('word/styles.xml', STYLES)
        archive.writestr('docProps/core.xml', core)
    return buffer.getvalue()
