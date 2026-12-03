"""Printable PDF reports."""
import re
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK, MUTED, LINE = colors.HexColor("#171a2e"), colors.HexColor("#5c627d"), colors.HexColor("#dfe2ee")
VERDICT_COLORS = {"TRUE": "#0b6fa8", "PARTIALLY TRUE": "#6b45d6", "FALSE": "#c92663", "UNVERIFIABLE": "#5b6384"}
STANCES = (("supports", "Supports", "#0b6fa8"), ("contradicts", "Contradicts", "#c92663"), ("unclassified", "Cited", "#5b6384"))
CONFIDENCE = {"high": "High confidence", "moderate": "Moderate confidence", "low": "Low confidence", "none": "Not enough evidence"}
WIDTH = A4[0] - 36 * mm


@lru_cache(1)
def fonts():
    """Use a system font with wide language coverage, or fall back to Helvetica."""
    for folder, regular, bold in (("C:/Windows/Fonts", "segoeui.ttf", "segoeuib.ttf"), ("C:/Windows/Fonts", "arial.ttf", "arialbd.ttf"),
                                  ("/usr/share/fonts/truetype/dejavu", "DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
                                  ("/System/Library/Fonts/Supplemental", "Arial.ttf", "Arial Bold.ttf")):
        if (Path(folder) / regular).exists() and (Path(folder) / bold).exists():
            pdfmetrics.registerFont(TTFont("Body", str(Path(folder) / regular)))
            pdfmetrics.registerFont(TTFont("Body-Bold", str(Path(folder) / bold)))
            pdfmetrics.registerFontFamily("Body", normal="Body", bold="Body-Bold", italic="Body", boldItalic="Body-Bold")
            return "Body", "Body-Bold"
    return "Helvetica", "Helvetica-Bold"


def styles():
    body, bold = fonts()
    base = ParagraphStyle("base", fontName=body, fontSize=9.5, leading=14, textColor=INK)
    return {
        "body": base,
        "small": ParagraphStyle("small", parent=base, fontSize=8, leading=11.5, textColor=MUTED),
        "title": ParagraphStyle("title", parent=base, fontName=bold, fontSize=17, leading=22),
        "h2": ParagraphStyle("h2", parent=base, fontName=bold, fontSize=12.5, leading=17, spaceBefore=12, spaceAfter=5),
        "claim": ParagraphStyle("claim", parent=base, fontName=bold, fontSize=10.5, leading=14.5),
    }


def text(value):
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value or ""))).replace("\n", "<br/>")


def link(url, label):
    return f'<a href={quoteattr(url)} color="#3454c8">{text(label)}</a>'


class VerdictBar(Flowable):
    """One bar split by how many claims got each verdict."""

    def __init__(self, counts):
        super().__init__()
        self.counts, self.width, self.height = [(v, n) for v, n in counts if n], WIDTH, 7

    def draw(self):
        total, x = sum(n for _, n in self.counts), 0
        usable = self.width - 2 * (len(self.counts) - 1)
        for verdict, n in self.counts:
            w = usable * n / total
            self.canv.setFillColor(colors.HexColor(VERDICT_COLORS[verdict]))
            self.canv.roundRect(x, 0, w, 7, 2.5, stroke=0, fill=1)
            x += w + 2


def build(story, heading):
    body, bold = fonts()

    def frame(canvas, doc):
        canvas.saveState()
        canvas.saveState()
        strip = canvas.beginPath()
        strip.rect(0, A4[1] - 5, A4[0], 5)
        canvas.clipPath(strip, stroke=0)
        canvas.linearGradient(0, 0, A4[0], 0, [colors.HexColor(c) for c in ("#22a6e8", "#8f6bf5", "#ee4d86")])
        canvas.restoreState()
        canvas.setFont(bold, 9)
        canvas.setFillColor(INK)
        canvas.drawString(18 * mm, A4[1] - 12 * mm, "FactMate AI")
        canvas.setFont(body, 8)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(A4[0] - 18 * mm, A4[1] - 12 * mm, heading)
        canvas.drawString(18 * mm, 10 * mm, "AI-assisted assessment of web evidence. Open the sources before relying on it.")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=20 * mm, bottomMargin=18 * mm,
                      title=heading, author="FactMate AI").build(story, onFirstPage=frame, onLaterPages=frame)
    return buffer.getvalue()


def verification_pdf(report):
    s = styles()
    counts = [(v, sum(c.verdict == v for c in report.claims)) for v in VERDICT_COLORS]
    story = [
        Paragraph(text(report.title), s["title"]), Spacer(1, 4),
        Paragraph(text(" · ".join(filter(None, [report.completed_at.strftime("%d %B %Y"), report.origin, f"{len(report.claims)} claims", f"{len(report.sources)} sources"]))), s["small"]),
        Spacer(1, 10),
        Paragraph(f'<font color="{VERDICT_COLORS[report.verdict]}"><b>{report.verdict}</b></font>', ParagraphStyle("v", parent=s["title"], fontSize=14)),
        Paragraph(text(report.summary), s["body"]), Spacer(1, 8)]
    if report.claims:
        story += [VerdictBar(counts), Spacer(1, 5),
                  Paragraph("&nbsp;&nbsp;&nbsp;".join(f'<font color="{VERDICT_COLORS[v]}">■</font> {n} {v.lower()}' for v, n in counts if n), s["small"])]
    if report.corrected_text and report.corrected_text != report.input_text:
        story += [Paragraph("Corrected version", s["h2"]), Paragraph(text(report.corrected_text), s["body"])]
    story.append(Paragraph("Claims and evidence", s["h2"]))
    for claim in report.claims:
        story += claim_block(claim, s)
    if report.sources:
        story.append(Paragraph("Sources", s["h2"]))
        for source in report.sources:
            dated = f", {source.published_on}" if source.published_on else ""
            story.append(Paragraph(f"[S{source.number}] {text(source.title)} ({text(source.domain)}{dated})<br/>{link(source.url, source.url[:120])}", s["small"]))
            story.append(Spacer(1, 3))
    return build(story, "Evidence report")


def claim_block(claim, s):
    color = VERDICT_COLORS[claim.verdict]
    head = Table([[Paragraph(f"{claim.position}. {text(claim.text)}", s["claim"]),
                   Paragraph(f'<font color="{color}"><b>{claim.verdict}</b></font><br/>{CONFIDENCE[claim.confidence]}', s["small"])]],
                 colWidths=[WIDTH - 38 * mm, 38 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEABOVE", (0, 0), (-1, 0), 1.2, colors.HexColor(color)),
                              ("LEFTPADDING", (0, 0), (0, 0), 0), ("TOPPADDING", (0, 0), (-1, -1), 6)]))
    lead = [head, Paragraph(text(claim.explanation), s["body"])]
    if claim.correction:
        lead.append(Paragraph(f"<b>Correction:</b> {text(claim.correction)}", s["body"]))
    blocks = [Spacer(1, 8), KeepTogether(lead)]
    if claim.confidence_factors:
        blocks += [Spacer(1, 3), Paragraph("<b>Confidence:</b> " + " ".join(text(f["detail"]) for f in claim.confidence_factors), s["small"])]
    rows = [[Paragraph(f'<font color="{c}"><b>{label}</b></font>', s["small"]),
             Paragraph(f"[S{e.source.number}] {text(e.source.domain)}" + (f": “{text(e.quote)}”" if e.quote else f": {text(e.reason)}" if e.reason else ""), s["small"])]
            for stance, label, c in STANCES for e in claim.evidence if e.stance == stance]
    if rows:
        table = Table(rows, colWidths=[23 * mm, WIDTH - 23 * mm])
        table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -2), 0.4, LINE),
                                   ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (0, 0), (0, -1), 0)]))
        blocks += [Spacer(1, 4), table]
    for c in claim.conflicts:
        label = {"genuine": "Sources disagree", "context": "Different context", "unresolved": "Possible disagreement"}[c.nature]
        blocks.append(Paragraph(f"<b>{label}:</b> S{c.evidence_a.source.number} and S{c.evidence_b.source.number}. {text(c.explanation)}", s["small"]))
    return blocks


def conversation_pdf(chat):
    s = styles()
    story = [Paragraph(text(chat.title), s["title"]), Paragraph(chat.created_at.strftime("%d %B %Y"), s["small"])]
    for m in chat.messages:
        if m.role == "user":
            story.append(Paragraph(text(m.content), s["h2"]))
            continue
        for line in filter(str.strip, m.content.split("\n")):
            rich = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text(line.strip()))
            story += [Paragraph(re.sub(r"^(?:[-*]|#+)\s+", lambda x: "• " if x[0][0] != "#" else "", rich), s["body"]), Spacer(1, 4)]
        if m.caveat:
            story.append(Paragraph(text(m.caveat), s["small"]))
        story.append(Spacer(1, 4))
        story += [Paragraph(f"[{x['number']}] {text(x['title'])}<br/>{link(x['url'], x['url'][:120])}", s["small"]) for x in m.sources]
    return build(story, "Research answer")
