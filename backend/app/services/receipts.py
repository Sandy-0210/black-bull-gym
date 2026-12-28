from decimal import Decimal
from pathlib import Path

from fpdf import FPDF

LOGO = Path(__file__).resolve().parent.parent / "assets" / "logo.jpg"

INK, MUTED, LINE, SHADE = (24, 24, 27), (113, 113, 122), (228, 228, 231), (246, 246, 247)
RED, GREEN = (190, 24, 24), (21, 128, 61)
LEFT, WIDTH = 12, 124  # A5 is 148 mm wide


def _latin(value) -> str:
    # Built-in PDF fonts are Latin-1 only; other scripts need an embedded Unicode font.
    return str(value).encode("latin-1", "replace").decode("latin-1")


def receipt_pdf(business, settings, member, sub, payment, balance) -> bytes:
    symbol = "Rs." if business.currency == "INR" else business.currency

    def money(value) -> str:
        return f"{symbol} {Decimal(value):,.2f}"

    pdf = FPDF(format="A5")
    pdf.set_margins(LEFT, 10, LEFT)
    pdf.set_auto_page_break(False)
    pdf.add_page()
    pdf.c_margin = 0

    def text(x, y, value, size=9, style="", color=INK, width=0, align="L"):
        pdf.set_font("Helvetica", style, size)
        pdf.set_text_color(*color)
        pdf.set_xy(x, y)
        pdf.cell(width or LEFT + WIDTH - x, size * 0.5, _latin(value), align=align)

    def rule(y, color=LINE, thickness=0.2):
        pdf.set_draw_color(*color)
        pdf.set_line_width(thickness)
        pdf.line(LEFT, y, LEFT + WIDTH, y)

    pdf.set_fill_color(*RED)
    pdf.rect(0, 0, 148, 3, "F")

    # Header: logo and gym on the left, document title on the right.
    left = LEFT
    if business.name.upper().startswith("BLACK BULL"):
        pdf.image(str(LOGO), x=LEFT - 2, y=7, w=28, h=28)
        left = LEFT + 29
    text(left, 12, business.name, 17, "B")
    y = 20
    if settings and settings.address:
        pdf.set_font("Helvetica", "", 7.5)
        pdf.set_text_color(*MUTED)
        pdf.set_xy(left, y)
        pdf.multi_cell(52, 3.5, _latin(settings.address), align="L", max_line_height=3.5)
        y = pdf.get_y() + 0.5
    if settings and settings.contact_phone:
        text(left, y, f"Phone: {settings.contact_phone}", 7.5, color=MUTED, width=52)
        y += 4
    handle = (settings.instagram_url if settings else "").split("?")[0].rstrip("/").rsplit("/", 1)[-1]
    if handle:
        text(left, y, f"Instagram: @{handle}", 7.5, color=MUTED, width=52)

    text(96, 12, "RECEIPT", 17, "B", RED, width=40, align="R")
    text(96, 21, payment.receipt_number, 9, "B", width=40, align="R")
    text(96, 26, payment.payment_date.strftime("%d %b %Y"), 8, color=MUTED, width=40, align="R")
    rule(39, INK, 0.5)

    # Who paid, and for what period.
    text(LEFT, 43, "BILLED TO", 7, "B", MUTED, width=60)
    text(LEFT, 48, member.full_name, 11, "B", width=62)
    text(LEFT, 54, f"Member ID: {member.member_code}", 8, color=MUTED, width=62)
    text(LEFT, 58.5, f"Phone: {member.phone}", 8, color=MUTED, width=62)
    text(80, 43, "MEMBERSHIP", 7, "B", MUTED)
    text(80, 48, sub.plan_name, 11, "B")
    if sub.start_date:
        text(80, 54, f"From: {sub.start_date:%d %b %Y}", 8, color=MUTED)
        text(80, 58.5, f"Valid till: {sub.expiry_date:%d %b %Y}", 8, color=MUTED)
    else:
        text(80, 54, "Starts once fully paid", 8, color=MUTED)

    # Charges.
    def band(y):
        pdf.set_fill_color(*SHADE)
        pdf.rect(LEFT, y, WIDTH, 8, "F")

    band(68)
    text(LEFT + 3, 70.2, "DESCRIPTION", 7, "B", MUTED, width=60)
    text(80, 70.2, "AMOUNT", 7, "B", MUTED, width=53, align="R")
    charges = [(f"{sub.plan_name} membership", money(sub.original_price))]
    if sub.joining_fee:
        charges.append(("Joining fee", money(sub.joining_fee)))
    if sub.discount:
        charges.append(("Discount", f"- {money(sub.discount)}"))
    if sub.tax_amount:
        charges.append(("Tax", money(sub.tax_amount)))
    y = 76
    for label, value in charges:
        text(LEFT + 3, y + 2.3, label, 9, width=70)
        text(80, y + 2.3, value, 9, width=53, align="R")
        y += 8.5
        rule(y)

    def total_line(y, label, value, style="", color=INK, size=9):
        text(68, y, label, size, style, color, width=35)
        text(100, y, value, size, style, color, width=33, align="R")

    y += 4
    total_line(y, "Total", money(sub.final_amount), "B")
    y += 6.5
    earlier = Decimal(sub.final_amount) - Decimal(balance) - Decimal(payment.amount)
    if earlier > 0:
        total_line(y, "Paid earlier", money(earlier), color=MUTED)
        y += 6.5
    band(y - 1)
    total_line(y + 0.7, "Paid now", money(payment.amount), "B", size=11)
    y += 11
    if balance > 0:
        total_line(y, "Pending amount", money(balance), "B", RED)

    # Payment details and status stamp, level with the totals.
    y += 12
    text(LEFT, y, "PAYMENT DETAILS", 7, "B", MUTED, width=60)
    text(LEFT, y + 5, f"Method: {payment.method.replace('_', ' ').title()}", 8.5, width=70)
    if payment.transaction_reference:
        text(LEFT, y + 10, f"Reference: {payment.transaction_reference}", 8.5, width=70)
    stamp, color = ("PAID IN FULL", GREEN) if balance <= 0 else ("PART PAYMENT", RED)
    pdf.set_draw_color(*color)
    pdf.set_line_width(0.7)
    pdf.rect(94, y + 1, 42, 11, round_corners=True, corner_radius=2)
    text(94, y + 4, stamp, 10, "B", color, width=42, align="C")

    rule(188)
    text(LEFT, 192, f"Thank you for training with {business.name}!", 10, "B", width=WIDTH, align="C")
    text(LEFT, 198, "This is a computer-generated receipt and needs no signature.", 7, color=MUTED,
         width=WIDTH, align="C")
    return bytes(pdf.output())
