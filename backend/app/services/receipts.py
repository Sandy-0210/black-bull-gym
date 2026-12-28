from pathlib import Path

from fpdf import FPDF

LOGO = Path(__file__).resolve().parent.parent / "assets" / "logo.jpg"


def _latin(value) -> str:
    # Built-in PDF fonts are Latin-1 only; other scripts need an embedded Unicode font.
    return str(value).encode("latin-1", "replace").decode("latin-1")


def receipt_pdf(business, settings, member, sub, payment, balance) -> bytes:
    pdf = FPDF(format="A5")
    pdf.add_page()
    pdf.set_fill_color(12, 12, 14)
    pdf.rect(0, 0, 148, 28, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 20)
    left = 10
    if business.name.upper().startswith("BLACK BULL"):
        pdf.image(str(LOGO), x=8, y=3, w=22, h=22)
        left = 34
    pdf.set_xy(left, 7)
    pdf.cell(0, 9, _latin(business.name))
    pdf.set_font("Helvetica", "", 8)
    pdf.set_xy(left, 17)
    pdf.cell(0, 5, _latin(" | ".join(x for x in (settings.address, settings.contact_phone) if x) if settings else ""))
    pdf.set_text_color(20, 20, 20)
    pdf.set_y(36)
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, "PAYMENT RECEIPT", new_x="LMARGIN", new_y="NEXT")
    rows = [
        ("Receipt no.", payment.receipt_number), ("Date", payment.payment_date.strftime("%d %b %Y")),
        ("Member", f"{member.full_name} ({member.member_code})"), ("Plan", sub.plan_name),
        ("Membership", f"{sub.start_date:%d %b %Y} to {sub.expiry_date:%d %b %Y}" if sub.start_date else "Not yet active"),
        ("Payment method", payment.method.replace("_", " ").title()),
        ("Reference", payment.transaction_reference or "-"),
        ("Subscription total", f"{business.currency} {sub.final_amount}"),
        ("Tax included", f"{business.currency} {sub.tax_amount}"),
        ("Amount received", f"{business.currency} {payment.amount}"),
        ("Balance due", f"{business.currency} {balance}"),
    ]
    for label, value in rows:
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(45, 7, label, border="B")
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 7, _latin(value), border="B", new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
