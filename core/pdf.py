"""
The company's document format: one PDF layout shared by the pro forma, order confirmation, delivery note,
purchase order and count sheet. The invoice has its own layout: see pdf_invoice.py.

Logo and company name at the top, the document title in a box, the company's details next to the
customer's or supplier's, a table with grey headings, then the terms, the bank details and the totals,
all inside a double border. Text is in Times New Roman.

Company and bank details come only from the company settings: nothing about the company is in the code.
Documents are always written in French, whatever the language of the screen.
"""
import io
import unicodedata
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import translation
from django.utils.translation import gettext as _
from PIL import Image as PILImage
from PIL import UnidentifiedImageError
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import BaseDocTemplate, Frame, Image, KeepTogether, PageTemplate, Paragraph, Spacer, Table

from .models import CompanySettings

# The PDF standard "Times" fonts: shown in Times New Roman by iPad, Windows and Mac.
FONT, BOLD, ITALIC, BOLD_ITALIC = "Times-Roman", "Times-Bold", "Times-Italic", "Times-BoldItalic"
SIZE = 12
GREY = colors.HexColor("#BFBFBF")
LINE = 0.8
BORDER = 9 * mm          # outer double border, from the edge of the page
MARGIN = 14 * mm         # text, from the edge of the page
WIDTH = A4[0] - 2 * MARGIN


@dataclass
class Column:
    title: str
    width: float         # millimetres; 0 = takes the width that is left (one column only)
    align: str = "left"


@dataclass
class Document:
    title: str
    number: str
    date: object
    columns: list
    rows: list                                      # one list of cells per line: text, or bytes for a picture
    reference: str = ""                             # line above the table, e.g. "DEVIS N° CV-2026-0001"
    party: list = field(default_factory=list)       # [(label, value)]: customer or supplier
    terms: list = field(default_factory=list)       # [(label, value)] under the table
    totals: list = field(default_factory=list)      # [(label, unit, amount)]
    notes: str = ""
    signatures: list = field(default_factory=list)
    stamp: str = ""                                 # e.g. "ANNULÉE", printed across the page

    def render(self):
        return render_pdf(self)


def clean(value):
    """Text that the Times fonts can write; a letter they do not have is replaced by the closest one."""
    out = []
    for ch in str(value if value is not None else "").replace("\u202f", "\xa0"):
        try:
            ch.encode("cp1252")
            out.append(ch)
        except UnicodeEncodeError:
            out.append(unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode() or "?")
    return "".join(out)


def text_style(font=FONT, size=SIZE, align=0):
    return ParagraphStyle(f"{font}{size}{align}", fontName=font, fontSize=size, leading=size * 1.2, alignment=align)


def paragraph(text, **style):
    return Paragraph(escape(clean(text)).replace("\n", "<br/>"), text_style(**style))


def labelled(pairs, size=SIZE):
    """'Label : value' lines, without the empty ones."""
    return [Paragraph(f"<b>{escape(clean(label))} :</b> " + escape(clean(value)).replace("\r", "").replace("\n", "<br/>"),
                      text_style(size=size))
            for label, value in pairs if str(value or "").strip()]


def picture(data, max_width, max_height, pixels=600):
    """A picture that fits the space, or None when the file cannot be read."""
    try:
        img = PILImage.open(io.BytesIO(bytes(data)))
        img.load()
    except (UnidentifiedImageError, OSError):
        return None
    img = img.convert("RGBA")
    background = PILImage.new("RGB", img.size, (255, 255, 255))
    background.paste(img, mask=img.split()[-1])
    background.thumbnail((pixels, pixels))
    out = io.BytesIO()
    background.save(out, "JPEG", quality=88)
    out.seek(0)
    scale = min(max_width / background.width, max_height / background.height)
    return Image(out, background.width * scale, background.height * scale)


# --- parts of the page ---------------------------------------------------------

def _heading(doc, company):
    logo = picture(company.logo_data, 44 * mm, 32 * mm, pixels=900) if company.has_logo else None
    name = [paragraph("STE", font=BOLD_ITALIC, size=18, align=TA_CENTER), Spacer(1, 2 * mm),
            paragraph(company.company_name, font=BOLD, size=18, align=TA_CENTER)]
    title = Table([[Paragraph(f"<u>{escape(clean(doc.title))}</u>", text_style(BOLD_ITALIC, 15, TA_CENTER))]],
                  colWidths=[54 * mm],
                  style=[("BOX", (0, 0), (-1, -1), 0.6, GREY), ("TOPPADDING", (0, 0), (-1, -1), 5),
                         ("BOTTOMPADDING", (0, 0), (-1, -1), 8)])
    date = paragraph(f"{_('Date')} : {doc.date:%d/%m/%Y}", font=BOLD, align=TA_RIGHT)
    return Table([[logo or "", name, [title, Spacer(1, 9 * mm), date]]],
                 colWidths=[46 * mm, WIDTH - 100 * mm, 54 * mm],
                 style=[("VALIGN", (0, 0), (-1, -1), "TOP"), ("VALIGN", (1, 0), (1, 0), "MIDDLE"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3)])


def _parties(doc, company):
    ours = labelled([
        (_("Company"), company.company_name), (_("RCCM No."), company.rccm), (_("NIU"), company.niu),
        (_("Address"), company.address), (_("Tel."), company.phone), (_("Email"), company.email),
        (_("Contact"), company.contact_name),
    ])
    return Table([[ours, labelled(doc.party)]], colWidths=[WIDTH * 0.56, WIDTH * 0.44],
                 style=[("GRID", (0, 0), (-1, -1), LINE, colors.black), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)])


def _lines(doc, filler=0):
    """The table; `filler` adds an empty space at the bottom so the frame goes down to the totals."""
    left = WIDTH - sum(c.width for c in doc.columns) * mm
    widths = [c.width * mm or left for c in doc.columns]
    data = [[paragraph(c.title, font=BOLD, align=TA_RIGHT if c.align == "right" else 0) for c in doc.columns]]
    for row in doc.rows:
        cells = []
        for col, width, value in zip(doc.columns, widths, row):
            if isinstance(value, (bytes, memoryview)):
                cells.append(picture(value, width - 8, 30 * mm) or "")
            elif col.align == "right":
                cells.append(clean(value))
            else:
                cells.append(paragraph(value, font=BOLD if width == left else FONT))
        data.append(cells)
    heights = [None] * len(data)
    if filler:
        data.append([""] * len(doc.columns))
        heights.append(filler)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), GREY), ("BOX", (0, 0), (-1, -1), LINE, colors.black),
        ("INNERGRID", (0, 0), (-1, 0), LINE, colors.black), ("LINEBELOW", (0, 0), (-1, 0), LINE, colors.black),
        ("LINEAFTER", (0, 0), (-2, -1), LINE, colors.black), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("FONT", (0, 1), (-1, -1), BOLD, SIZE, SIZE * 1.2),
        ("TOPPADDING", (0, 1), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if len(data) > 2:
        style.append(("LINEBELOW", (0, 1), (-1, len(doc.rows)), 0.4, GREY))
    style += [("ALIGN", (i, 1), (i, -1), "RIGHT") for i, c in enumerate(doc.columns) if c.align == "right"]
    return Table(data, colWidths=widths, rowHeights=heights, repeatRows=1, style=style)


def _bottom(doc):
    parts = [Spacer(1, 4 * mm)]
    if doc.totals:
        rows = [[paragraph(label, font=BOLD), unit, clean(amount)] for label, unit, amount in doc.totals]
        totals = Table(rows, colWidths=[35 * mm, 14 * mm, 33 * mm],
                       style=[("GRID", (0, 0), (-1, -1), LINE, colors.black), ("FONT", (0, 0), (-1, -1), BOLD, SIZE),
                              ("ALIGN", (1, 0), (1, -1), "CENTER"), ("ALIGN", (2, 0), (2, -1), "RIGHT"),
                              ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 4),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 4)])
        parts.append(Table([[labelled(doc.terms), totals]], colWidths=[WIDTH - 82 * mm, 82 * mm],
                           style=[("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                  ("RIGHTPADDING", (0, 0), (0, 0), 8), ("RIGHTPADDING", (1, 0), (1, 0), 0),
                                  ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    else:
        parts += labelled(doc.terms)
    if doc.notes.strip():
        parts += [Spacer(1, 3 * mm), paragraph(doc.notes)]
    if doc.signatures:
        n = len(doc.signatures)
        parts += [Spacer(1, 6 * mm),
                  Table([[paragraph(s, font=BOLD, align=TA_CENTER) for s in doc.signatures]], colWidths=[WIDTH / n] * n,
                        style=[("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 24 * mm)])]
    return parts


def draw_stamp(canvas, text):
    if text:
        canvas.saveState()
        canvas.setFillColor(colors.Color(0.8, 0, 0, alpha=0.18))
        canvas.setFont(BOLD, 80)
        canvas.translate(A4[0] / 2, A4[1] / 2)
        canvas.rotate(45)
        canvas.drawCentredString(0, -25, clean(text))
        canvas.restoreState()


class NumberedCanvas(Canvas):
    """Writes 'Page 1 / 3' once the number of pages is known; nothing on a single-page document."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pages = []

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        for state in self._pages:
            self.__dict__.update(state)
            if len(self._pages) > 1:
                self.setFont(FONT, 10)
                self.drawRightString(A4[0] - MARGIN, 4.5 * mm, f"Page {self._pageNumber} / {len(self._pages)}")
            super().showPage()
        super().save()


def render_pdf(doc):
    """The document as PDF bytes."""
    company = CompanySettings.get()

    def page(canvas, _template):
        canvas.saveState()
        canvas.setLineWidth(0.7)
        for inset in (BORDER, BORDER + 0.8 * mm):
            canvas.rect(inset, inset, A4[0] - 2 * inset, A4[1] - 2 * inset)
        if canvas.getPageNumber() > 1:
            canvas.setFont(FONT, 10)
            canvas.drawString(MARGIN, 4.5 * mm, clean(f"{doc.title} {doc.number}"))
        draw_stamp(canvas, doc.stamp)
        canvas.restoreState()

    height = A4[1] - 2 * (BORDER + 4 * mm)

    def story(filler=0, measure=False):
        ref = [Spacer(1, 4 * mm), paragraph(doc.reference, font=BOLD), Spacer(1, 1.5 * mm)] if doc.reference else \
            [Spacer(1, 5 * mm)]
        return [_heading(doc, company), _parties(doc, company), *ref, _lines(doc, filler),
                *(_bottom(doc) if measure else [KeepTogether(_bottom(doc))])]

    used = sum(part.wrap(WIDTH, height)[1] for part in story(measure=True))
    free = height - used - 4
    out = io.BytesIO()
    template = BaseDocTemplate(out, pagesize=A4, title=clean(f"{doc.title} {doc.number}"),
                               author=clean(company.company_name))
    template.addPageTemplates(PageTemplate(
        frames=[Frame(MARGIN, BORDER + 4 * mm, WIDTH, height, 0, 0, 0, 0)], onPage=page))
    template.build(story(free if free > 5 * mm else 0), canvasmaker=NumberedCanvas)
    return out.getvalue()


def pdf_response(build, *args):
    """Builds the document in French and shows it in the browser, ready to print, save or send."""
    with translation.override("fr"):
        doc = build(*args)
        data = doc.render()
    name = "".join(ch if ch.isalnum() else "-" for ch in
                   unicodedata.normalize("NFKD", f"{doc.title}-{doc.number}").encode("ascii", "ignore").decode())
    response = HttpResponse(data, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{name}.pdf"'
    response["Cache-Control"] = "private, no-store"
    return response


# --- terms shared by the sales documents ------------------------------------------

def sales_terms(company, quote=False):
    """Payment terms and bank details, as filled in the company settings; empty ones are left out."""
    terms = [(_("Payment due"), company.payment_terms)]
    if quote:
        terms.append((_("Quote valid for"), company.quote_validity))
    return terms + [
        (_("Payment by"), company.payment_method), (_("Transport"), company.transport_mode),
        (_("Country of origin"), company.origin_country), (_("Bank"), company.bank_name),
        (_("SWIFT code"), company.bank_swift), (_("Bank code"), company.bank_code),
        (_("Account No."), company.bank_account), (_("Account name"), company.bank_account_name),
        (_("IBAN"), company.bank_iban),
    ]
