"""
The company's invoice: logo and activity at the top, "DOIT" with the customer's name, a table with blue
headings, NET A PAYER, the amount in words, the stamp, and the company's details at the foot.
"""
import io
from dataclasses import dataclass
from decimal import Decimal
from xml.sax.saxutils import escape

from django.utils.formats import date_format
from django.utils.translation import gettext as _
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import BaseDocTemplate, Frame, KeepTogether, PageTemplate, Paragraph, Spacer, Table

from .models import CompanySettings
from .pdf import BOLD, FONT, NumberedCanvas, clean, draw_stamp, paragraph, picture, text_style
from .templatetags.sp import fcfa

BLUE = colors.HexColor("#4472C4")
PURPLE = colors.HexColor("#5B4A9E")
ORANGE = colors.HexColor("#E0A458")
MARGIN = 18 * mm
WIDTH = A4[0] - 2 * MARGIN
FOOT = 26 * mm
SIZE = 13


@dataclass
class Invoice:
    number: str
    date: object
    customer: str
    rows: list           # [name, quantity, unit price, amount]
    total: Decimal
    phone: str = ""
    niu: str = ""
    stamp: str = ""

    @property
    def title(self):
        return _("INVOICE")

    def render(self):
        return render_invoice(self)


# --- the amount in words, in French --------------------------------------------

UNITS = ("zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize "
         "dix-sept dix-huit dix-neuf").split()
TENS = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante", 8: "quatre-vingt"}


def _below_100(n, final):
    if n < 20:
        return UNITS[n]
    tens = n // 10 - (1 if n // 10 in (7, 9) else 0)
    rest = n - tens * 10
    if rest == 0:
        return TENS[tens] + ("s" if tens == 8 and final else "")
    if rest in (1, 11) and tens != 8:
        return f"{TENS[tens]} et {UNITS[rest]}"
    return f"{TENS[tens]}-{UNITS[rest]}"


def _below_1000(n, final=True):
    """`final`: 'cents' and 'quatre-vingts' take an s, except before 'mille'."""
    hundreds, rest = divmod(n, 100)
    words = []
    if hundreds:
        words.append("cent" if hundreds == 1 else
                     f"{UNITS[hundreds]} cent" + ("s" if not rest and final else ""))
    if rest:
        words.append(_below_100(rest, final))
    return " ".join(words)


def amount_in_words(amount):
    """200000 -> 'deux cent mille francs CFA'."""
    n = int(Decimal(amount).quantize(Decimal("1")))
    words, rest = [], n
    for value, name in ((10**9, "milliard"), (10**6, "million")):
        count, rest = divmod(rest, value)
        if count:
            words.append(f"{_below_1000(count) if count < 1000 else fcfa(count)} {name}{'s' if count > 1 else ''}")
    thousands, units = divmod(rest, 1000)
    if thousands:
        words.append("mille" if thousands == 1 else f"{_below_1000(thousands, final=False)} mille")
    if units:
        words.append(_below_1000(units))
    of = "de " if n and not rest else ""
    return f"{' '.join(words) or UNITS[0]} {of}franc{'s' if n > 1 else ''} CFA"


# --- the page ------------------------------------------------------------------

def _letterhead(company):
    logo = picture(company.logo_data, 50 * mm, 30 * mm, pixels=900) if company.has_logo else None
    name = [paragraph(f"STE {company.company_name}", font=BOLD, size=19, align=TA_CENTER), Spacer(1, 2 * mm),
            paragraph(company.activity, font=BOLD, size=11, align=TA_CENTER)]
    return Table([[logo or "", name]], colWidths=[57 * mm, WIDTH - 57 * mm], style=[
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEAFTER", (0, 0), (0, 0), 1.2, BLUE),
        ("LEFTPADDING", (0, 0), (0, 0), 0), ("LEFTPADDING", (1, 0), (1, 0), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 0)])


def _customer(doc):
    date = date_format(doc.date, "d F Y").title()
    city = CompanySettings.get().city
    pairs = [("DOIT", doc.customer), ("TEL", doc.phone), ("NIU", doc.niu)]
    rows = [[paragraph(label, font=BOLD, size=SIZE), paragraph(f": {value}", font=BOLD, size=SIZE)]
            for label, value in pairs if value]
    return [
        paragraph(f"{city}, le {date}" if city else f"Le {date}", size=SIZE, align=TA_RIGHT), Spacer(1, 9 * mm),
        Table(rows, colWidths=[17 * mm, 68 * mm], hAlign="RIGHT", style=[
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]),
        Spacer(1, 9 * mm),
        Paragraph(f"<u>{escape(clean(f'FACTURE N° {doc.number}'))}</u>", text_style(BOLD, 15)), Spacer(1, 5 * mm),
    ]


def _table(doc):
    data = [["DESIGNATION", "QTE", "PRIX UNITAIRE", "TOTAL"]]
    for name, quantity, price, amount in doc.rows:
        data.append([paragraph(name, size=SIZE), clean(quantity).zfill(2), clean(price), clean(amount)])
    heights = [11 * mm] + [None] * len(doc.rows)
    if len(doc.rows) < 5:
        data.append([""] * 4)
        heights.append(13 * mm)
    data.append(["NET A PAYER", "", "", clean(fcfa(doc.total))])
    heights.append(12 * mm)
    return Table(data, colWidths=[WIDTH - 105 * mm, 22 * mm, 41 * mm, 42 * mm], rowHeights=heights, repeatRows=1, style=[
        ("GRID", (0, 0), (-1, -1), 0.8, colors.black), ("BACKGROUND", (0, 0), (-1, 0), BLUE),
        ("FONT", (0, 0), (-1, -1), FONT, SIZE, SIZE * 1.2), ("FONT", (0, 0), (-1, 0), BOLD, SIZE),
        ("FONT", (0, -1), (-1, -1), BOLD, SIZE + 1), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("SPAN", (0, -1), (2, -1)), ("NOSPLIT", (0, -2), (-1, -1)),
        ("TOPPADDING", (0, 1), (-1, -1), 6), ("BOTTOMPADDING", (0, 1), (-1, -1), 8)])


def _stamp(doc, company):
    """The company stamp, bottom right; an empty space without one, or on a cancelled invoice."""
    image = picture(company.stamp_data, 42 * mm, 42 * mm, pixels=800) if company.stamp_data and not doc.stamp else None
    if image is None:
        return Spacer(1, 42 * mm)
    image.hAlign = "RIGHT"
    return image


def render_invoice(doc):
    """The invoice as PDF bytes."""
    company = CompanySettings.get()

    def foot(canvas, _template):
        canvas.saveState()
        canvas.setStrokeColor(PURPLE)
        canvas.line(MARGIN, 21 * mm, A4[0] - MARGIN, 21 * mm)
        lines = [[("Adresse", " ".join(company.address.split())), ("Email", company.email)],
                 [("Tél", company.phone), ("NIU", company.niu), ("RCCM", company.rccm)]]
        y = 16 * mm
        for pairs in lines:
            text = clean("     ".join(f"{label} : {value}" for label, value in pairs if value))
            size = 11
            while size > 7 and canvas.stringWidth(text, BOLD, size) > WIDTH:
                size -= 0.5
            canvas.setFont(BOLD, size)
            canvas.drawCentredString(A4[0] / 2, y, text)
            y -= 5 * mm
        canvas.restoreState()
        draw_stamp(canvas, doc.stamp)

    words = escape(clean(amount_in_words(doc.total).upper()))
    rule = Table([[""]], colWidths=[WIDTH], rowHeights=[1.2 * mm],
                 style=[("LINEABOVE", (0, 0), (-1, 0), 1.2, PURPLE), ("LINEBELOW", (0, 0), (-1, 0), 1.2, ORANGE)])
    story = [
        _letterhead(company), Spacer(1, 4 * mm), rule, Spacer(1, 8 * mm), *_customer(doc), _table(doc),
        # The stamp, or the empty space to stamp by hand, stays on the same page as the amount.
        KeepTogether([Spacer(1, 8 * mm),
                      Paragraph(f"Arrêté la présente facture à la somme de <b>{words}</b>", text_style(FONT, SIZE)),
                      Spacer(1, 4 * mm), _stamp(doc, company)]),
    ]
    out = io.BytesIO()
    template = BaseDocTemplate(out, pagesize=A4, title=clean(f"{doc.title} {doc.number}"),
                               author=clean(company.company_name))
    template.addPageTemplates(PageTemplate(
        frames=[Frame(MARGIN, FOOT, WIDTH, A4[1] - FOOT - 14 * mm, 0, 0, 0, 0)], onPage=foot))
    template.build(story, canvasmaker=NumberedCanvas)
    return out.getvalue()
