"""Subscription rules: dates, activation, renewal, freeze and status."""
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from dateutil.relativedelta import relativedelta
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Payment, PaymentAdjustment, Subscription, SubscriptionHistory, utcnow


def expiry_for(start: date, value: int, unit: str) -> date:
    """Last valid day. 1 Jan + 1 month -> 31 Jan; 31 Jan + 1 month -> end of February."""
    if unit == "DAY":
        return start + timedelta(days=value - 1)
    end = start + relativedelta(months=value)
    return end if end.day < start.day else end - timedelta(days=1)


def price_breakdown(price: Decimal, discount: Decimal, joining_fee: Decimal, tax_percent: Decimal):
    taxable = price + joining_fee - discount
    if taxable < 0:
        raise HTTPException(422, "Discount cannot exceed the price")
    tax = (taxable * tax_percent / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
    return tax, taxable + tax


def effective_status(sub: Subscription, today: date, soon_days: int = 7) -> str:
    if sub.status != "ACTIVE":
        return sub.status
    if sub.expiry_date < today:
        return "EXPIRED"
    if (sub.expiry_date - today).days <= soon_days:
        return "EXPIRING_SOON"
    return "ACTIVE"  # includes a paid renewal that starts in the future


def amount_paid(db: Session, sub: Subscription) -> Decimal:
    paid = db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(
        Payment.subscription_id == sub.id, Payment.status == "VERIFIED"))
    refunded = db.scalar(select(func.coalesce(func.sum(PaymentAdjustment.amount), 0))
                         .join(Payment, Payment.id == PaymentAdjustment.payment_id)
                         .where(Payment.subscription_id == sub.id))
    return Decimal(paid) - Decimal(refunded)


# Fully refunded payments are left out of payment lists (the record stays for reports).
NOT_FULLY_REFUNDED = Payment.amount > (
    select(func.coalesce(func.sum(PaymentAdjustment.amount), 0))
    .where(PaymentAdjustment.payment_id == Payment.id).correlate(Payment).scalar_subquery())


def history(db: Session, sub: Subscription, action: str, user_id, **detail) -> None:
    clean = {k: (v if isinstance(v, (int, str, bool, type(None))) else str(v)) for k, v in detail.items()}
    db.add(SubscriptionHistory(business_id=sub.business_id, subscription_id=sub.id, action=action,
                               performed_by=user_id, detail=clean))


def current_expiry(db: Session, member_id, exclude_id=None) -> date | None:
    query = select(func.max(Subscription.expiry_date)).where(
        Subscription.member_id == member_id, Subscription.status.in_(("ACTIVE", "FROZEN")))
    if exclude_id:
        query = query.where(Subscription.id != exclude_id)
    return db.scalar(query)


def activate(db: Session, sub: Subscription, today: date, user_id, reason: str = "payment complete") -> None:
    """Start a pending subscription. A live membership is extended; a lapsed one restarts today."""
    if sub.status != "PENDING_PAYMENT":
        return  # already processed: makes repeated payment callbacks harmless
    old = db.get(Subscription, sub.replaces_id) if sub.replaces_id else None
    if old and old.status == "ACTIVE":
        old.status = "CANCELLED"
        history(db, old, "REPLACED", user_id, new_plan=sub.plan_name)
        db.flush()
    last = current_expiry(db, sub.member_id, exclude_id=sub.id)
    if last and last >= today:
        start = max(last + timedelta(days=1), sub.requested_start_date or today)
    else:
        start = sub.requested_start_date or today
    sub.start_date = start
    sub.expiry_date = expiry_for(start, sub.duration_value, sub.duration_unit)
    sub.status = "ACTIVE"
    sub.activated_at = utcnow()
    history(db, sub, "ACTIVATED", user_id, reason=reason, start=start, expiry=sub.expiry_date)


def _later(db: Session, sub: Subscription):
    return db.scalars(select(Subscription).where(
        Subscription.member_id == sub.member_id, Subscription.id != sub.id,
        Subscription.status == "ACTIVE", Subscription.start_date > sub.expiry_date)).all()


def shift_end(db: Session, sub: Subscription, days: int, user_id, action: str, **detail) -> None:
    """Add days to one subscription and push any queued renewals back by the same amount."""
    queued = _later(db, sub)
    sub.expiry_date += timedelta(days=days)
    for other in queued:
        other.start_date += timedelta(days=days)
        other.expiry_date += timedelta(days=days)
        history(db, other, "SHIFTED", user_id, days=days)
    history(db, sub, action, user_id, days=days, expiry=sub.expiry_date, **detail)


def freeze(db: Session, sub: Subscription, today: date, user_id, reason: str) -> None:
    if sub.status != "ACTIVE" or not (sub.start_date <= today <= sub.expiry_date):
        raise HTTPException(409, "Only a current, active membership can be frozen")
    sub.status = "FROZEN"
    sub.frozen_on = today
    history(db, sub, "FROZEN", user_id, reason=reason)


def resume(db: Session, sub: Subscription, today: date, user_id) -> None:
    if sub.status != "FROZEN":
        raise HTTPException(409, "Membership is not frozen")
    days = (today - sub.frozen_on).days
    sub.status = "ACTIVE"
    sub.frozen_on = None
    shift_end(db, sub, days, user_id, "RESUMED")
