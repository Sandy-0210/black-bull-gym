"""Dashboard, attendance, reports, notifications and gym settings."""
import hashlib
import hmac
import uuid
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.relativedelta import relativedelta
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from ..config import get_settings
from ..db import set_tenant
from ..deps import Ctx, get_owned, owner, staff
from ..models import (
    Attendance, Business, BusinessSettings, Member, Notification, Payment, PaymentAdjustment,
    Subscription, User, UserRole, WhatsAppMessage, utcnow,
)
from ..schemas import GymSettingsIn, QrIn, StaffIn
from ..services.common import audit, row_dict
from ..services.onboarding import create_user
from ..services.subscriptions import amount_paid
from .members import summaries

router = APIRouter()
SENT = ("SENT", "DELIVERED", "READ")


# ---- dashboard ------------------------------------------------------------

@router.get("/dashboard")
def dashboard(ctx: Ctx = Depends(staff)):
    db, bid, today = ctx.db, ctx.business_id, ctx.today()
    month_start = today.replace(day=1)
    first_month = month_start - relativedelta(months=5)
    members = summaries(ctx, db.scalars(select(Member).where(Member.business_id == bid)).all())
    live = [m for m in members if m["is_active"]]
    covered = [m for m in live if m["status"] in ("ACTIVE", "EXPIRING_SOON")]

    subs = db.scalars(select(Subscription).where(Subscription.business_id == bid)).all()
    pending_total = sum((max(s.final_amount - amount_paid(db, s), Decimal(0))
                         for s in subs if s.status == "PENDING_PAYMENT"), Decimal(0))
    payments = db.scalars(select(Payment).where(
        Payment.business_id == bid, Payment.status == "VERIFIED", Payment.payment_date >= first_month)).all()
    refunds = db.scalars(select(PaymentAdjustment).where(
        PaymentAdjustment.business_id == bid, PaymentAdjustment.adjustment_date >= first_month)).all()

    months = [first_month + relativedelta(months=i) for i in range(6)]
    key = lambda d: (d.year, d.month)
    monthly = []
    for month in months:
        activated = [s for s in subs if s.activated_at and key(s.activated_at.date()) == key(month)]
        monthly.append({
            "month": month.strftime("%b"),
            "revenue": float(sum((p.amount for p in payments if key(p.payment_date) == key(month)), Decimal(0))
                             - sum((r.amount for r in refunds if key(r.adjustment_date) == key(month)), Decimal(0))),
            "registrations": sum(key(date.fromisoformat(str(m["registration_date"]))) == key(month) for m in members),
            "renewals": sum(s.is_renewal for s in activated),
            "new": sum(not s.is_renewal for s in activated),
        })

    week_ago = today - timedelta(days=13)
    visits = dict(db.execute(select(Attendance.visit_date, func.count()).where(
        Attendance.business_id == bid, Attendance.visit_date >= week_ago).group_by(Attendance.visit_date)).all())
    plans: dict[str, int] = {}
    for m in covered:
        plans[m["plan_name"]] = plans.get(m["plan_name"], 0) + 1

    zone = ZoneInfo(ctx.business.timezone)
    day_start = datetime.combine(month_start, time.min, zone).astimezone(timezone.utc)
    wa = dict(db.execute(select(WhatsAppMessage.status, func.count()).where(
        WhatsAppMessage.business_id == bid, WhatsAppMessage.created_at >= day_start)
        .group_by(WhatsAppMessage.status)).all())

    def brief(m):
        return {k: m[k] for k in ("id", "member_code", "full_name", "phone", "status", "plan_name", "expiry_date")}

    def days_left(m):
        return (m["expiry_date"] - today).days

    upcoming = sorted((m for m in live if m["status"] == "EXPIRING_SOON"), key=lambda m: m["expiry_date"])
    lapsed = sorted((m for m in live if m["status"] == "EXPIRED"), key=lambda m: m["expiry_date"], reverse=True)
    recent_payments = db.execute(select(Payment, Member).join(Member, Member.id == Payment.member_id)
                                 .where(Payment.business_id == bid)
                                 .order_by(Payment.created_at.desc()).limit(6)).all()
    checkins = db.execute(select(Attendance, Member).join(Member, Member.id == Attendance.member_id)
                          .where(Attendance.business_id == bid, Attendance.visit_date == today)
                          .order_by(Attendance.check_in_at.desc()).limit(8)).all()
    activated_subs = [s for s in subs if s.status in ("ACTIVE", "FROZEN") or s.activated_at]
    retention = []
    for month in months:
        ended = [s for s in activated_subs if s.status == "ACTIVE" and s.expiry_date < today
                 and key(s.expiry_date) == key(month)]
        kept = sum(any(o.member_id == s.member_id and o.status in ("ACTIVE", "FROZEN")
                       and o.expiry_date > s.expiry_date for o in activated_subs) for s in ended)
        retention.append({"month": month.strftime("%b"), "rate": round(100 * kept / len(ended)) if ended else 0})
    expiry_trend = []
    for i in range(6):
        month = month_start + relativedelta(months=i)
        expiry_trend.append({"month": month.strftime("%b"), "expiring": sum(
            1 for m in live if m["expiry_date"] and key(m["expiry_date"]) == key(month))})
    return {
        "retention": retention, "expiry_trend": expiry_trend,
        "failed_messages": [{"id": m.id, "body": m.error, "key": m.template_key} for m in db.scalars(
            select(WhatsAppMessage).where(WhatsAppMessage.business_id == bid, WhatsAppMessage.status == "FAILED")
            .order_by(WhatsAppMessage.created_at.desc()).limit(6))],
        "kpis": {
            "total_members": len(members), "active_members": len(covered),
            "expiring_7_days": sum(1 for m in covered if m["expiry_date"] and days_left(m) <= 7),
            "expiring_today": sum(1 for m in covered if m["expiry_date"] == today),
            "expired": len(lapsed),
            "new_this_month": sum(m["registration_date"] >= month_start for m in members),
            "attendance_today": visits.get(today, 0),
            "monthly_revenue": monthly[-1]["revenue"] if ctx.is_owner else None,
            "pending_payments": float(pending_total),
            "whatsapp_sent": sum(wa.get(s, 0) for s in SENT), "whatsapp_failed": wa.get("FAILED", 0),
        },
        "monthly": monthly if ctx.is_owner else [{**m, "revenue": None} for m in monthly],
        "daily_attendance": [{"day": (week_ago + timedelta(days=i)).strftime("%d %b"),
                              "visits": visits.get(week_ago + timedelta(days=i), 0)} for i in range(14)],
        "plan_distribution": [{"name": n, "value": v} for n, v in sorted(plans.items())],
        "upcoming_renewals": [brief(m) for m in upcoming[:8]],
        "follow_up": [brief(m) for m in lapsed[:8]],
        "recent_members": [brief(m) for m in sorted(members, key=lambda m: m["created_at"], reverse=True)[:6]],
        "recent_payments": [{"id": p.id, "member_name": m.full_name, "amount": p.amount, "method": p.method,
                             "status": p.status, "date": p.payment_date} for p, m in recent_payments],
        "todays_checkins": [{"id": a.id, "member_name": m.full_name, "at": a.check_in_at} for a, m in checkins],
    }


# ---- attendance -----------------------------------------------------------

@router.get("/attendance")
def attendance(day: date | None = None, ctx: Ctx = Depends(staff)):
    day = day or ctx.today()
    rows = ctx.db.execute(select(Attendance, Member).join(Member, Member.id == Attendance.member_id)
                          .where(Attendance.business_id == ctx.business_id, Attendance.visit_date == day)
                          .order_by(Attendance.check_in_at.desc()))
    return [{**row_dict(a), "member_name": m.full_name, "member_code": m.member_code} for a, m in rows]


@router.post("/attendance/check-in/{member_id}", status_code=201)
def check_in(member_id: uuid.UUID, ctx: Ctx = Depends(staff)):
    member = get_owned(ctx, Member, member_id, "Member")
    today = ctx.today()
    covered = ctx.db.scalar(select(Subscription.id).where(
        Subscription.member_id == member.id, Subscription.status == "ACTIVE",
        Subscription.start_date <= today, Subscription.expiry_date >= today).limit(1))
    if not (member.is_active and covered):
        raise HTTPException(409, f"{member.full_name} has no active membership today")
    # Close a visit left open on an earlier day.
    for stale in ctx.db.scalars(select(Attendance).where(
            Attendance.member_id == member.id, Attendance.check_out_at.is_(None), Attendance.visit_date < today)):
        stale.check_out_at = stale.check_in_at
    ctx.db.flush()
    visit = Attendance(business_id=ctx.business_id, member_id=member.id, visit_date=today)
    ctx.db.add(visit)
    try:
        ctx.db.commit()
    except IntegrityError:
        ctx.db.rollback()
        raise HTTPException(409, "Already checked in")
    return row_dict(visit)


@router.post("/attendance/{visit_id}/check-out")
def check_out(visit_id: uuid.UUID, ctx: Ctx = Depends(staff)):
    visit = get_owned(ctx, Attendance, visit_id, "Visit")
    if visit.check_out_at:
        raise HTTPException(409, "Already checked out")
    visit.check_out_at = utcnow()
    ctx.db.commit()
    return row_dict(visit)


# ---- QR check-in and visit insights ----------------------------------------

def qr_code_for(business_id, member_id) -> str:
    """Signed, so a member card cannot be forged from a member ID."""
    secret = (get_settings().encryption_key or get_settings().jwt_secret).encode()
    mac = hmac.new(secret, f"qr:{business_id}:{member_id}".encode(), hashlib.sha256).hexdigest()[:24]
    return f"GYM1.{member_id.hex}.{mac}"


@router.get("/attendance/qr/{member_id}")
def member_qr(member_id: uuid.UUID, ctx: Ctx = Depends(staff)):
    member = get_owned(ctx, Member, member_id, "Member")
    return {"code": qr_code_for(ctx.business_id, member.id)}


@router.post("/attendance/qr")
def scan(body: QrIn, ctx: Ctx = Depends(staff)):
    """First scan checks in; a later scan (after 5 minutes) checks out."""
    try:
        _, hex_id, _ = body.code.split(".")
        member_id = uuid.UUID(hex_id)
    except ValueError:
        raise HTTPException(422, "Not a membership QR code")
    if not hmac.compare_digest(body.code.encode(), qr_code_for(ctx.business_id, member_id).encode()):
        raise HTTPException(422, "This QR code is not valid for this gym")
    member = get_owned(ctx, Member, member_id, "Member")
    visit = ctx.db.scalar(select(Attendance).where(
        Attendance.member_id == member.id, Attendance.check_out_at.is_(None),
        Attendance.visit_date == ctx.today()))
    if visit:
        started = visit.check_in_at if visit.check_in_at.tzinfo else visit.check_in_at.replace(tzinfo=timezone.utc)
        if utcnow() - started < timedelta(minutes=5):
            return {"action": "ALREADY_IN", "member": member.full_name}
        visit.check_out_at = utcnow()
        ctx.db.commit()
        return {"action": "CHECKED_OUT", "member": member.full_name}
    check_in(member.id, ctx)
    ctx.db.execute(update(Attendance).where(Attendance.member_id == member.id, Attendance.check_out_at.is_(None))
                   .values(method="QR"))
    ctx.db.commit()
    return {"action": "CHECKED_IN", "member": member.full_name}


def inactive_members(ctx: Ctx, days: int) -> list[dict]:
    """Members with a live membership who have not visited for `days` days."""
    today = ctx.today()
    cutoff = today - timedelta(days=days)
    last = dict(ctx.db.execute(select(Attendance.member_id, func.max(Attendance.visit_date))
                               .where(Attendance.business_id == ctx.business_id)
                               .group_by(Attendance.member_id)).all())
    members = summaries(ctx, ctx.db.scalars(select(Member).where(Member.business_id == ctx.business_id)).all())
    return [{"id": m["id"], "member_code": m["member_code"], "full_name": m["full_name"], "phone": m["phone"],
             "last_visit": last.get(m["id"])} for m in members
            if m["status"] in ("ACTIVE", "EXPIRING_SOON") and m["registration_date"] <= cutoff
            and (last.get(m["id"]) is None or last[m["id"]] <= cutoff)]


@router.get("/attendance/insights")
def insights(ctx: Ctx = Depends(staff)):
    today, zone = ctx.today(), ZoneInfo(ctx.business.timezone)
    days = ctx.db.scalar(select(BusinessSettings.inactive_after_days).where(
        BusinessSettings.business_id == ctx.business_id)) or 15
    rows = ctx.db.execute(select(Attendance.check_in_at, Attendance.visit_date, Member.full_name)
                          .join(Member, Member.id == Attendance.member_id)
                          .where(Attendance.business_id == ctx.business_id,
                                 Attendance.visit_date >= today - timedelta(days=29))).all()
    hours, frequent, month = Counter(), Counter(), 0
    for at, visit_date, name in rows:
        hours[(at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(zone).hour] += 1
        frequent[name] += 1
        month += visit_date >= today.replace(day=1)
    return {"inactive_after_days": days, "inactive": inactive_members(ctx, days), "month_visits": month,
            "peak_hours": [{"hour": f"{h:02d}:00", "visits": hours[h]} for h in sorted(hours)],
            "frequent": [{"name": n, "visits": v} for n, v in frequent.most_common(10)]}


# ---- notifications and settings -------------------------------------------

@router.get("/notifications")
def notifications(ctx: Ctx = Depends(staff)):
    return [row_dict(n) for n in ctx.db.scalars(select(Notification).where(
        Notification.business_id == ctx.business_id, Notification.read_at.is_(None))
        .order_by(Notification.created_at.desc()).limit(50))]


@router.post("/notifications/read", status_code=204)
def read_notifications(ctx: Ctx = Depends(staff)):
    for n in ctx.db.scalars(select(Notification).where(
            Notification.business_id == ctx.business_id, Notification.read_at.is_(None))):
        n.read_at = utcnow()
    ctx.db.commit()


def _gym_view(ctx: Ctx, gym: Business, settings: BusinessSettings) -> dict:
    return {"name": gym.name, "timezone": gym.timezone, "address": settings.address,
            "contact_phone": settings.contact_phone, "expiring_soon_days": settings.expiring_soon_days,
            "reminder_hour": settings.reminder_hour, "inactive_after_days": settings.inactive_after_days,
            "instagram_url": settings.instagram_url}


def _gym(ctx: Ctx):
    gym = ctx.db.get(Business, ctx.business_id)
    settings = ctx.db.scalar(select(BusinessSettings).where(BusinessSettings.business_id == ctx.business_id))
    return gym, settings


@router.get("/settings")
def read_gym(ctx: Ctx = Depends(owner)):
    return _gym_view(ctx, *_gym(ctx))


@router.put("/settings")
def save_gym(body: GymSettingsIn, ctx: Ctx = Depends(owner)):
    try:
        ZoneInfo(body.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, "Unknown timezone")
    gym, settings = _gym(ctx)
    gym.name, gym.timezone = body.name, body.timezone
    for field in ("address", "contact_phone", "expiring_soon_days", "reminder_hour", "inactive_after_days", "instagram_url"):
        setattr(settings, field, getattr(body, field))
    audit(ctx.db, ctx.business_id, ctx.user.id, "UPDATE", "business_settings", settings.id)
    ctx.db.commit()
    return _gym_view(ctx, gym, settings)


@router.get("/staff")
def list_staff(ctx: Ctx = Depends(owner)):
    rows = ctx.db.execute(select(User, UserRole.role).join(UserRole, UserRole.user_id == User.id)
                          .where(User.business_id == ctx.business_id, UserRole.role != "MEMBER").order_by(User.full_name))
    return [{"id": u.id, "email": u.email, "full_name": u.full_name, "role": r, "is_active": u.is_active}
            for u, r in rows]


@router.post("/staff", status_code=201)
def add_staff(body: StaffIn, ctx: Ctx = Depends(owner)):
    # Email is unique platform-wide, so the duplicate check must see every gym.
    set_tenant(ctx.db, ctx.business_id, bypass=True)
    user = create_user(ctx.db, ctx.business_id, body.email, body.full_name, body.role,
                       body.password, body.supabase_user_id)
    audit(ctx.db, ctx.business_id, ctx.user.id, "CREATE", "user", user.id, role=body.role)
    ctx.db.commit()
    return {"id": user.id}


@router.post("/staff/{user_id}/toggle", status_code=204)
def toggle_staff(user_id: uuid.UUID, ctx: Ctx = Depends(owner)):
    user = get_owned(ctx, User, user_id, "User")
    if user.id == ctx.user.id:
        raise HTTPException(409, "You cannot disable your own account")
    user.is_active = not user.is_active
    user.token_version += 1
    audit(ctx.db, ctx.business_id, ctx.user.id, "TOGGLE", "user", user.id, active=user.is_active)
    ctx.db.commit()
