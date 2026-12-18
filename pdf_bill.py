"""Builds the monthly bill PDF (uses reportlab, works on Windows/Mac/Linux)."""
import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

GREEN = colors.HexColor("#126b48")
LIGHT = colors.HexColor("#e8f5ee")


def _rs(value):
    # "Rs." is used instead of the rupee sign because the built-in PDF fonts
    # do not contain that glyph.
    return f"Rs. {value:,.2f}"


def _qty(value):
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text or "0"


def build_bill_pdf(vendor, customer, bill, month_label):
    """Return the PDF as bytes.

    bill: dict with litres, milk_amount, previous_balance, total, paid, due,
          days (list of dicts: date, morning, evening, amount),
          payments (list of dicts: paid_on, method, amount)
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=16 * mm, bottomMargin=16 * mm,
        title=f"Milk bill - {customer['name']} - {month_label}",
        author=vendor["shop_name"],
    )
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=styles["Title"], textColor=GREEN, fontSize=20, spaceAfter=2)
    sub = ParagraphStyle("sub", parent=styles["Normal"], textColor=colors.grey, alignment=1)
    h2 = ParagraphStyle("h2", parent=styles["Heading3"], textColor=GREEN, spaceBefore=10)
    body = styles["Normal"]

    def esc(text):
        return (str(text or "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    story = [
        Paragraph(esc(vendor["shop_name"]), h1),
        Paragraph(f"{esc(vendor['owner_name'])} | Phone: {esc(vendor['phone'])}", sub),
        Spacer(1, 8),
        Paragraph(f"<b>Milk Bill - {esc(month_label)}</b>", styles["Heading2"]),
        Paragraph(
            f"<b>Customer:</b> {esc(customer['name'])}<br/>"
            f"<b>Phone:</b> {esc(customer['phone'] or '-')}<br/>"
            f"<b>Address:</b> {esc(customer['address'] or '-')}<br/>"
            f"<b>Milk:</b> {esc(customer['milk_type'].title())} @ {_rs(customer['rate_per_litre'])} per litre",
            body,
        ),
        Spacer(1, 8),
    ]

    summary = [
        ["Milk delivered this month", f"{_qty(bill['litres'])} L"],
        ["Milk amount", _rs(bill["milk_amount"])],
        ["Previous balance", _rs(bill["previous_balance"])],
        ["Total", _rs(bill["total"])],
        ["Paid this month", _rs(bill["paid"])],
        ["Balance due", _rs(bill["due"])],
    ]
    t = Table(summary, colWidths=[95 * mm, 60 * mm], hAlign="LEFT")
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("BACKGROUND", (0, 3), (-1, 3), LIGHT),
        ("BACKGROUND", (0, 5), (-1, 5), GREEN),
        ("TEXTCOLOR", (0, 5), (-1, 5), colors.white),
        ("FONTNAME", (0, 3), (-1, 3), "Helvetica-Bold"),
        ("FONTNAME", (0, 5), (-1, 5), "Helvetica-Bold"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t)

    if bill["days"]:
        story.append(Paragraph("Daily deliveries", h2))
        rows = [["Date", "Morning (L)", "Evening (L)", "Amount"]]
        for d in bill["days"]:
            rows.append([d["date"].strftime("%d %b %Y"), _qty(d["morning"]), _qty(d["evening"]), _rs(d["amount"])])
        dt = Table(rows, repeatRows=1, colWidths=[45 * mm, 35 * mm, 35 * mm, 40 * mm], hAlign="LEFT")
        dt.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), GREEN),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.lightgrey),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
        ]))
        story.append(dt)

    if bill["payments"]:
        story.append(Paragraph("Payments received this month", h2))
        rows = [["Date", "Method", "Amount"]]
        for p in bill["payments"]:
            rows.append([p["paid_on"].strftime("%d %b %Y"), p["method"].upper(), _rs(p["amount"])])
        pt = Table(rows, repeatRows=1, colWidths=[45 * mm, 35 * mm, 40 * mm], hAlign="LEFT")
        pt.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), GREEN),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.lightgrey),
            ("ALIGN", (2, 0), (2, -1), "RIGHT"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
        ]))
        story.append(pt)

    story.append(Spacer(1, 14))
    story.append(Paragraph("Thank you for choosing " + esc(vendor["shop_name"]) + ".", sub))

    doc.build(story)
    return buf.getvalue()
