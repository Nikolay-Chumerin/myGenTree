"""Render a ``report.Report`` as HTML, Markdown, DOCX or PDF; each returns bytes.

Every entry carries an anchor and every ``Link`` jumps to one inside the same document:
``id``/``href="#…"`` in HTML and Markdown, bookmarks in DOCX, internal links in PDF.
"""

import html
import os
import re
import zipfile
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from .report import Link

FORMATS = {  # format -> (file extension, MIME type)
    "html": ("html", "text/html; charset=utf-8"),
    "md": ("md", "text/markdown; charset=utf-8"),
    "docx": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "pdf": ("pdf", "application/pdf"),
}


def render(report, fmt, lang="en"):
    return {"html": render_html, "md": render_markdown, "docx": render_docx, "pdf": render_pdf}[fmt](report, lang)


# ---------- HTML ----------

_HTML_STYLE = """
body { font: 16px/1.5 Georgia, 'DejaVu Serif', serif; max-width: 46rem; margin: 2rem auto; padding: 0 1rem; color: #222; }
h1 { margin-bottom: 0; } .subtitle { color: #666; margin-top: .25rem; }
h2 { border-bottom: 1px solid #ccc; margin-top: 2rem; }
h3 { margin: 1.25rem 0 .25rem; font-size: 1.1rem; }
dl { display: grid; grid-template-columns: max-content 1fr; gap: .1rem 1rem; margin: 0 0 0 1.5rem; }
dt { color: #666; } dd { margin: 0; white-space: pre-line; }
a { color: #1a5fb4; } :target h3, h3:target { background: #fff3bf; }
"""


def render_html(report, lang="en"):
    out = [f'<!DOCTYPE html>\n<html lang="{html.escape(lang)}"><head><meta charset="utf-8">',
           f"<title>{html.escape(report.title)}</title><style>{_HTML_STYLE}</style></head><body>",
           f"<h1>{html.escape(report.title)}</h1>", f'<p class="subtitle">{html.escape(report.subtitle)}</p>']
    for section in report.sections:
        if section.heading:
            out.append(f"<h2>{html.escape(section.heading)}</h2>")
        for entry in section.entries:
            out.append(f'<section id="{entry.anchor}"><h3>{entry.number}. {html.escape(entry.name)}</h3>')
            if entry.lines:
                out.append("<dl>" + "".join(f"<dt>{html.escape(label)}</dt><dd>{_html_segments(segments)}</dd>"
                                            for label, segments in entry.lines) + "</dl>")
            out.append("</section>")
    out.append("</body></html>\n")
    return "\n".join(out).encode("utf-8")


def _html_segments(segments):
    return "".join(f'<a href="#{s.anchor}">{html.escape(s.text)}</a>' if isinstance(s, Link) else html.escape(s)
                   for s in segments)


# ---------- Markdown ----------

_MD_SPECIAL = re.compile(r"([\\`*_\[\]<>#|])")


def _md(text):
    return _MD_SPECIAL.sub(r"\\\1", text)


def render_markdown(report, lang="en"):
    out = [f"# {_md(report.title)}", "", f"_{_md(report.subtitle)}_", ""]
    for section in report.sections:
        if section.heading:
            out += [f"## {_md(section.heading)}", ""]
        for entry in section.entries:
            out += [f'### <a id="{entry.anchor}"></a>{entry.number}. {_md(entry.name)}', ""]
            for label, segments in entry.lines:
                text = "".join(f"[{_md(s.text)}](#{s.anchor})" if isinstance(s, Link) else _md(s) for s in segments)
                out.append(f"- **{_md(label)}:** " + text.replace("\n", "  \n  "))
            out.append("")
    return "\n".join(out).encode("utf-8")


# ---------- DOCX (minimal WordprocessingML, no dependency) ----------

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_DOCX_FILES = {
    "[Content_Types].xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>'),
    "_rels/.rels": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Target="word/document.xml" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/></Relationships>'),
    "word/_rels/document.xml.rels": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Target="styles.xml" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"/></Relationships>'),
    "word/styles.xml": (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {_W}>'
        '<w:docDefaults><w:rPrDefault><w:rPr><w:sz w:val="22"/></w:rPr></w:rPrDefault></w:docDefaults>'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
        '<w:pPr><w:spacing w:after="40"/></w:pPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/>'
        '<w:rPr><w:b/><w:sz w:val="40"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="360" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr>'
        '<w:rPr><w:b/><w:sz w:val="30"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="200" w:after="40"/><w:outlineLvl w:val="1"/></w:pPr>'
        '<w:rPr><w:b/><w:sz w:val="24"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Detail"><w:name w:val="Detail"/><w:basedOn w:val="Normal"/>'
        '<w:pPr><w:ind w:left="360"/></w:pPr></w:style>'
        '<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/>'
        '<w:rPr><w:color w:val="1A5FB4"/><w:u w:val="single"/></w:rPr></w:style></w:styles>'),
}


def _docx_run(text, bold=False):
    props = "<w:rPr><w:b/></w:rPr>" if bold else ""
    lines = text.split("\n")
    body = "<w:br/>".join(f'<w:t xml:space="preserve">{xml_escape(line)}</w:t>' for line in lines)
    return f"<w:r>{props}{body}</w:r>"


def _docx_paragraph(style, runs):
    return f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>{runs}</w:p>'


def render_docx(report, lang="en"):
    body = [_docx_paragraph("Title", _docx_run(report.title)), _docx_paragraph("Normal", _docx_run(report.subtitle))]
    for section in report.sections:
        if section.heading:
            body.append(_docx_paragraph("Heading1", _docx_run(section.heading)))
        for entry in section.entries:
            bookmark = (f'<w:bookmarkStart w:id="{entry.number}" w:name="{entry.anchor}"/>'
                        f'{_docx_run(f"{entry.number}. {entry.name}")}<w:bookmarkEnd w:id="{entry.number}"/>')
            body.append(_docx_paragraph("Heading2", bookmark))
            for label, segments in entry.lines:
                runs = _docx_run(f"{label}: ", bold=True) + "".join(
                    f'<w:hyperlink w:anchor="{s.anchor}"><w:r><w:rPr><w:rStyle w:val="Hyperlink"/></w:rPr>'
                    f'<w:t xml:space="preserve">{xml_escape(s.text)}</w:t></w:r></w:hyperlink>'
                    if isinstance(s, Link) else _docx_run(s) for s in segments)
                body.append(_docx_paragraph("Detail", runs))
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {_W}><w:body>'
                + "".join(body) + "<w:sectPr/></w:body></w:document>")
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in _DOCX_FILES.items():
            zf.writestr(name, content)
        zf.writestr("word/document.xml", document)
    return buf.getvalue()


# ---------- PDF ----------

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "C:/Windows/Fonts/arial.ttf",
)


class FontMissing(RuntimeError):
    pass


def pdf_font():
    """(regular, bold) TrueType paths: ``PDF_FONT`` if set, else the first installed candidate."""
    configured = os.environ.get("PDF_FONT", "")
    for candidate in ([configured] if configured else FONT_CANDIDATES):
        path = Path(candidate)
        if path.is_file():
            bold = path.with_name(path.name.replace("-Regular", "").replace(".ttf", "-Bold.ttf"))
            return str(path), str(bold if bold.is_file() else path)
    raise FontMissing("no Unicode TrueType font found for PDF export; set PDF_FONT to a .ttf file")


def render_pdf(report, lang="en"):
    from fpdf import FPDF  # imported lazily: only PDF export needs it

    regular, bold = pdf_font()
    pdf = FPDF(format="A4")
    pdf.set_title(report.title)
    pdf.set_lang(lang)
    pdf.add_font("body", "", regular)
    pdf.add_font("body", "B", bold)
    pdf.set_auto_page_break(True, margin=15)
    pdf.add_page()
    links = {e.anchor: pdf.add_link() for s in report.sections for e in s.entries}
    left, line = pdf.l_margin, 5.5

    pdf.set_font("body", "B", 18)
    pdf.multi_cell(0, 9, report.title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("body", "", 10)
    pdf.multi_cell(0, 6, report.subtitle, new_x="LMARGIN", new_y="NEXT")
    for section in report.sections:
        if section.heading:
            pdf.ln(4)
            pdf.set_font("body", "B", 14)
            pdf.multi_cell(0, 8, section.heading, new_x="LMARGIN", new_y="NEXT")
        for entry in section.entries:
            if pdf.get_y() > pdf.page_break_trigger - 20:  # keep a name together with its first lines
                pdf.add_page()
            pdf.ln(2)
            pdf.set_link(links[entry.anchor], y=pdf.get_y(), page=pdf.page_no())
            pdf.set_font("body", "B", 11)
            pdf.multi_cell(0, 6, f"{entry.number}. {entry.name}", new_x="LMARGIN", new_y="NEXT")
            pdf.set_left_margin(left + 6)
            pdf.set_x(left + 6)
            for label, segments in entry.lines:
                pdf.set_font("body", "B", 10)
                pdf.write(line, f"{label}: ")
                pdf.set_font("body", "", 10)
                for s in segments:
                    if isinstance(s, Link):
                        pdf.set_text_color(26, 95, 180)
                        pdf.write(line, s.text, link=links[s.anchor])
                        pdf.set_text_color(0)
                    else:
                        pdf.write(line, s)
                pdf.ln(line)
            pdf.set_left_margin(left)
            pdf.set_x(left)
    return bytes(pdf.output())
