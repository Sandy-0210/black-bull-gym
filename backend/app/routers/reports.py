"""Reports as CSV, Excel or PDF, with date and plan filters."""
import csv
import io
import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Response
from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy import select

from ..deps import Ctx, owner
from ..models import (
    Attendance, Member, Payment, PaymentAdjustment, Subscription, Trainer, TrainerAssignment, TrainingSession,
)
from ..services.common import csv_safe
from .members import summaries

router = APIRouter()
MEMBER_COLUMNS = ["member_code", "full_name", "phone", "plan_name", "registration_date", "expiry_date", "status"]


def build(ctx: Ctx, name: str, start: date, end: date, plan_id: uuid.UUID | None):
    db, bid = ctx.db, ctx.business_id

    def on_plan(column):
        if not plan_id:
            return []
        return [column.in_(select(Subscription.id).where(Subscription.plan_id == plan_id))]

    def payments():
        return db.execute(select(Payment, Member).join(Member, Member.id == Payment.member_id)
                          .where(Payment.business_id == bid, Payment.payment_date.between(start, end),
                                 *on_plan(Payment.subscription_id)).order_by(Payment.payment_date)).all()

    def refunds():
        return db.execute(select(PaymentAdjustment, Payment).join(Payment, Payment.id == PaymentAdjustment.payment_id)
                          .where(PaymentAdjustment.business_id == bid,
                                 PaymentAdjustment.adjustment_date.between(start, end),
                                 *on_plan(Payment.subscription_id))).all()

    def revenue(label):
        totals = defaultdict(lambda: [0, Decimal(0), Decimal(0)])
        for payment, _ in payments():
            if payment.status == "VERIFIED":
                row = totals[label(payment.payment_date)]
                row[0] += 1
                row[1] += payment.amount
        for adjustment, _ in refunds():
            totals[label(adjustment.adjustment_date)][2] += adjustment.amount
        return [[k, v[0], v[1], v[2], v[1] - v[2]] for k, v in sorted(totals.items())]

    if name == "payments":
        return (["date", "receipt", "member_id", "member", "amount", "method", "reference", "status"],
                [[p.payment_date, p.receipt_number, m.member_code, m.full_name, p.amount, p.method,
                  p.transaction_reference, p.status] for p, m in payments()])
    if name == "refunds":
        return (["date", "receipt", "amount", "reason"],
                [[a.adjustment_date, p.receipt_number, a.amount, a.reason] for a, p in refunds()])
    if name in ("daily_collection", "monthly_revenue"):
        fmt = "%Y-%m-%d" if name == "daily_collection" else "%Y-%m"
        return (["period", "payments", "collected", "refunded", "net"], revenue(lambda d: d.strftime(fmt)))
    if name in ("active", "expired", "expiring", "registrations"):
        members = summaries(ctx, db.scalars(select(Member).where(Member.business_id == bid)).all())
        if plan_id:
            members = [m for m in members if m["plan_id"] == plan_id]
        if name == "active":
            picked = [m for m in members if m["status"] in ("ACTIVE", "EXPIRING_SOON")]
        elif name == "expired":
            picked = [m for m in members if m["status"] == "EXPIRED"]
        else:
            field = "expiry_date" if name == "expiring" else "registration_date"
            picked = sorted((m for m in members if m[field] and start <= m[field] <= end), key=lambda m: m[field])
        return MEMBER_COLUMNS, [[m[c] for c in MEMBER_COLUMNS] for m in picked]
    if name == "attendance":
        return (["date", "member_id", "member", "check_in_utc", "check_out_utc", "method"],
                [[a.visit_date, m.member_code, m.full_name, a.check_in_at.replace(tzinfo=None),
                  a.check_out_at and a.check_out_at.replace(tzinfo=None), a.method] for a, m in db.execute(
                    select(Attendance, Member).join(Member, Member.id == Attendance.member_id)
                    .where(Attendance.business_id == bid, Attendance.visit_date.between(start, end))
                    .order_by(Attendance.check_in_at))])
    if name == "renewal_conversion":
        subs = db.execute(select(Subscription, Member).join(Member, Member.id == Subscription.member_id)
                          .where(Subscription.business_id == bid,
                                 Subscription.status.in_(("ACTIVE", "FROZEN")))).all()
        rows = [[m.member_code, m.full_name, s.plan_name, s.expiry_date,
                 "yes" if any(o.member_id == s.member_id and o.expiry_date > s.expiry_date for o, _ in subs) else "no"]
                for s, m in subs if start <= s.expiry_date <= end and (not plan_id or s.plan_id == plan_id)]
        renewed = sum(r[-1] == "yes" for r in rows)
        rate = f"{round(100 * renewed / len(rows))}%" if rows else "-"
        return (["member_code", "full_name", "plan_name", "expiry_date", "renewed"],
                rows + [["TOTAL", f"{renewed} of {len(rows)} renewed", "", "", rate]])
    if name == "trainers":
        trainers = db.scalars(select(Trainer).where(Trainer.business_id == bid, Trainer.deleted_at.is_(None))).all()
        assigned = db.scalars(select(TrainerAssignment).where(TrainerAssignment.business_id == bid)).all()
        sessions = db.scalars(select(TrainingSession).where(TrainingSession.business_id == bid)).all()
        return (["trainer", "specialisation", "assigned_members", "sessions_completed", "sessions_scheduled"],
                [[t.name, t.specialisation, sum(a.trainer_id == t.id for a in assigned),
                  *[sum(s.trainer_id == t.id and s.status == status and start <= s.starts_at.date() <= end
                        for s in sessions) for status in ("COMPLETED", "SCHEDULED")]] for t in trainers])
    raise HTTPException(404, "Unknown report")


def _latin(value) -> str:
    return ("" if value is None else str(value)).encode("latin-1", "replace").decode("latin-1")


def to_pdf(title: str, header: list, rows: list) -> bytes:
    pdf = FPDF(orientation="L", format="A4")
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 9, _latin(title), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 8)
    with pdf.table() as table:
        table.row([h.replace("_", " ").title() for h in header])
        for row in rows:
            table.row([_latin(v) for v in row])
    return bytes(pdf.output())


def to_xlsx(header: list, rows: list) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.append(header)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for row in rows:
        sheet.append([csv_safe(v) if isinstance(v, str) else v for v in row])
    for column in sheet.columns:
        sheet.column_dimensions[column[0].column_letter].width = 18
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


@router.get("/reports/{name}.{fmt}")
def report(name: str, fmt: str, start: date | None = None, end: date | None = None,
           plan_id: uuid.UUID | None = None, ctx: Ctx = Depends(owner)):
    today = ctx.today()
    start, end = start or today.replace(day=1), end or today
    header, rows = build(ctx, name, start, end, plan_id)
    if fmt == "csv":
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(header)
        writer.writerows([[csv_safe(v) for v in row] for row in rows])
        data, media = out.getvalue(), "text/csv"
    elif fmt == "xlsx":
        data, media = to_xlsx(header, rows), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif fmt == "pdf":
        title = f"{ctx.business.name} - {name.replace('_', ' ').title()} ({start} to {end})"
        data, media = to_pdf(title, header, rows), "application/pdf"
    else:
        raise HTTPException(404, "Unknown format")
    return Response(data, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{name}_{start}_{end}.{fmt}"'})
