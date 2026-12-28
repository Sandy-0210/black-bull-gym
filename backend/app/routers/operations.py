"""Dashboard, notifications and gym settings."""
import uuid
from datetime import date, datetime, time, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.relativedelta import relativedelta
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select

from ..db import set_tenant
from ..deps import Ctx, get_owned, staff, owner_only
from ..models import (
    Business, BusinessSettings, Member, Notification, Payment, PaymentAdjustment,
    Subscription, User, UserRole, WhatsAppMessage, utcnow,
)
from ..schemas import GymSettingsIn, StaffIn
from ..services.common import audit, row_dict
from ..services.onboarding import create_user
from ..services.subscriptions import NOT_FULLY_REFUNDED, amount_paid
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
    live_ids = {m["id"] for m in live}
    pending_total = sum((max(s.final_amount - amount_paid(db, s), Decimal(0))
                         for s in subs if s.status == "PENDING_PAYMENT" and s.member_id in live_ids), Decimal(0))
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
                                 .where(Payment.business_id == bid, NOT_FULLY_REFUNDED)
                                 .order_by(Payment.created_at.desc()).limit(6)).all()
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
            "total_members": len(live), "active_members": len(covered),
            "expiring_7_days": sum(1 for m in covered if m["expiry_date"] and days_left(m) <= 7),
            "expiring_today": sum(1 for m in covered if m["expiry_date"] == today),
            "expired": len(lapsed),
            "new_this_month": sum(m["registration_date"] >= month_start for m in live),
            "monthly_revenue": monthly[-1]["revenue"] if ctx.can_manage else None,
            "pending_payments": float(pending_total),
            "whatsapp_sent": sum(wa.get(s, 0) for s in SENT), "whatsapp_failed": wa.get("FAILED", 0),
        },
        "monthly": monthly if ctx.can_manage else [{**m, "revenue": None} for m in monthly],
        "plan_distribution": [{"name": n, "value": v} for n, v in sorted(plans.items())],
        "upcoming_renewals": [brief(m) for m in upcoming[:8]],
        "follow_up": [brief(m) for m in lapsed[:8]],
        "recent_members": [brief(m) for m in sorted(members, key=lambda m: m["created_at"], reverse=True)[:6]],
        "recent_payments": [{"id": p.id, "member_name": m.full_name, "amount": p.amount, "method": p.method,
                             "status": p.status, "date": p.payment_date} for p, m in recent_payments],
    }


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
def read_gym(ctx: Ctx = Depends(staff)):
    return _gym_view(ctx, *_gym(ctx))


@router.put("/settings")
def save_gym(body: GymSettingsIn, ctx: Ctx = Depends(staff)):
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
def list_staff(ctx: Ctx = Depends(owner_only)):
    rows = ctx.db.execute(select(User, UserRole.role).join(UserRole, UserRole.user_id == User.id)
                          .where(User.business_id == ctx.business_id, UserRole.role != "MEMBER").order_by(User.full_name))
    return [{"id": u.id, "email": u.email, "full_name": u.full_name, "role": r, "is_active": u.is_active}
            for u, r in rows]


@router.post("/staff", status_code=201)
def add_staff(body: StaffIn, ctx: Ctx = Depends(owner_only)):
    # Email is unique platform-wide, so the duplicate check must see every gym.
    set_tenant(ctx.db, ctx.business_id, bypass=True)
    user = create_user(ctx.db, ctx.business_id, body.email, body.full_name, body.role,
                       body.password, body.supabase_user_id)
    audit(ctx.db, ctx.business_id, ctx.user.id, "CREATE", "user", user.id, role=body.role)
    ctx.db.commit()
    return {"id": user.id}


@router.post("/staff/{user_id}/toggle", status_code=204)
def toggle_staff(user_id: uuid.UUID, ctx: Ctx = Depends(owner_only)):
    user = get_owned(ctx, User, user_id, "User")
    if user.id == ctx.user.id:
        raise HTTPException(409, "You cannot disable your own account")
    user.is_active = not user.is_active
    user.token_version += 1
    audit(ctx.db, ctx.business_id, ctx.user.id, "TOGGLE", "user", user.id, active=user.is_active)
    ctx.db.commit()


@router.post("/staff/{user_id}/remove", status_code=204)
def remove_staff(user_id: uuid.UUID, ctx: Ctx = Depends(owner_only)):
    """Take away a disabled login for good. The row stays, listed nowhere, so past actions still point to it."""
    user = get_owned(ctx, User, user_id, "User")
    roles = ctx.db.scalars(select(UserRole).where(UserRole.user_id == user.id)).all()
    if not roles or any(r.role == "MEMBER" for r in roles):
        raise HTTPException(404, "User not found")
    if user.is_active:
        raise HTTPException(409, "Disable this login first")
    for role in roles:
        ctx.db.delete(role)
    user.email = f"removed-{user.id}@invalid.example"  # frees the address for a new login
    user.auth_provider_id = None
    user.token_version += 1
    audit(ctx.db, ctx.business_id, ctx.user.id, "DELETE", "user", user.id)
    ctx.db.commit()
