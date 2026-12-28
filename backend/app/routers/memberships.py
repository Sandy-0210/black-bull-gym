"""Plans, subscriptions, renewals and payments."""
import uuid
from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from ..deps import Ctx, get_owned, staff
from ..models import (
    Business, BusinessSettings, Member, MembershipPlan, Payment, PaymentAdjustment, Subscription,
)
from ..schemas import ChangePlanIn, DatesIn, ExtendIn, PaymentIn, PlanIn, ReasonIn, RefundIn, SubscriptionIn
from ..services import subscriptions as rules
from ..services.common import audit, row_dict
from ..services.receipts import receipt_pdf
from ..services.whatsapp import notify_member

router = APIRouter()


# ---- plans ----------------------------------------------------------------

@router.get("/plans")
def plans(ctx: Ctx = Depends(staff)):
    return [row_dict(p) for p in ctx.db.scalars(select(MembershipPlan).where(
        MembershipPlan.business_id == ctx.business_id)
        .order_by(MembershipPlan.duration_unit, MembershipPlan.duration_value))]


@router.post("/plans", status_code=201)
def create_plan(body: PlanIn, ctx: Ctx = Depends(staff)):
    rules.price_breakdown(body.price, body.discount, body.joining_fee, body.tax_percent)
    plan = MembershipPlan(business_id=ctx.business_id, **body.model_dump())
    ctx.db.add(plan)
    ctx.db.flush()
    audit(ctx.db, ctx.business_id, ctx.user.id, "CREATE", "plan", plan.id)
    ctx.db.commit()
    return row_dict(plan)


@router.put("/plans/{plan_id}")
def update_plan(plan_id: uuid.UUID, body: PlanIn, ctx: Ctx = Depends(staff)):
    rules.price_breakdown(body.price, body.discount, body.joining_fee, body.tax_percent)
    plan = get_owned(ctx, MembershipPlan, plan_id, "Plan")
    for key, value in body.model_dump().items():
        setattr(plan, key, value)
    audit(ctx.db, ctx.business_id, ctx.user.id, "UPDATE", "plan", plan.id, price=str(plan.price))
    ctx.db.commit()
    return row_dict(plan)


@router.post("/plans/{plan_id}/remove", status_code=204)
def remove_plan(plan_id: uuid.UUID, ctx: Ctx = Depends(staff)):
    """Delete a plan. Memberships already sold keep their own copy of its name, duration and price."""
    plan = get_owned(ctx, MembershipPlan, plan_id, "Plan")
    for sold in ctx.db.scalars(select(Subscription).where(
            Subscription.business_id == ctx.business_id, Subscription.plan_id == plan.id)):
        sold.plan_id = None
    ctx.db.flush()  # unlink before the row goes
    audit(ctx.db, ctx.business_id, ctx.user.id, "DELETE", "plan", plan.id, name=plan.name)
    ctx.db.delete(plan)
    ctx.db.commit()


# ---- subscriptions --------------------------------------------------------

def _sub_view(ctx: Ctx, sub: Subscription, member: Member | None = None, soon: int = 7) -> dict:
    paid = rules.amount_paid(ctx.db, sub)
    member = member or ctx.db.get(Member, sub.member_id)
    return {**row_dict(sub, exclude=("idempotency_key",)), "paid": paid,
            "balance": 0 if sub.status == "CANCELLED" else max(sub.final_amount - paid, 0),
            "effective_status": rules.effective_status(sub, ctx.today(), soon),
            "member_name": member.full_name, "member_code": member.member_code}


@router.get("/subscriptions")
def list_subscriptions(status: str = "", limit: int = Query(200, ge=1, le=1000), ctx: Ctx = Depends(staff)):
    soon = ctx.db.scalar(select(BusinessSettings.expiring_soon_days).where(
        BusinessSettings.business_id == ctx.business_id)) or 7
    query = (select(Subscription, Member).join(Member, Member.id == Subscription.member_id)
             .where(Subscription.business_id == ctx.business_id, Member.is_active)
             .order_by(Subscription.created_at.desc()))
    today = ctx.today()
    conditions = {
        "PENDING_PAYMENT": [Subscription.status == "PENDING_PAYMENT"],
        "FROZEN": [Subscription.status == "FROZEN"],
        "CANCELLED": [Subscription.status == "CANCELLED"],
        "EXPIRED": [Subscription.status == "ACTIVE", Subscription.expiry_date < today],
        "EXPIRING_SOON": [Subscription.status == "ACTIVE",
                          Subscription.expiry_date.between(today, today + timedelta(days=soon))],
        "ACTIVE": [Subscription.status == "ACTIVE", Subscription.expiry_date > today + timedelta(days=soon)],
    }
    if status:
        query = query.where(*conditions.get(status, [Subscription.status == status]))
    if status in ("EXPIRED", "EXPIRING_SOON"):
        # A member who has already renewed (paid, running later) needs no follow-up.
        later = aliased(Subscription)
        query = query.where(~select(later.id).where(
            later.member_id == Subscription.member_id, later.status.in_(("ACTIVE", "FROZEN")),
            later.expiry_date > Subscription.expiry_date).exists())
    return [_sub_view(ctx, s, m, soon) for s, m in ctx.db.execute(query.limit(limit))]


@router.post("/subscriptions", status_code=201)
def create_subscription(body: SubscriptionIn, response: Response, ctx: Ctx = Depends(staff)):
    """Create a new or renewal subscription. It stays unpaid and inactive until payment is verified."""
    db = ctx.db
    member = get_owned(ctx, Member, body.member_id, "Member", lock=True)
    existing = db.scalar(select(Subscription).where(
        Subscription.business_id == ctx.business_id, Subscription.idempotency_key == body.idempotency_key))
    if existing:
        if existing.member_id != member.id:
            raise HTTPException(409, "This request key was already used")
        response.status_code = 200
        return _sub_view(ctx, existing, member)
    if not member.is_active:
        raise HTTPException(409, "Reactivate the member first")
    if db.scalar(select(Subscription.id).where(
            Subscription.member_id == member.id, Subscription.status == "PENDING_PAYMENT")):
        raise HTTPException(409, "This member already has an unpaid subscription. Collect payment or cancel it.")
    if body.start_date and not ctx.can_manage:
        raise HTTPException(403, "Only the owner can set a custom start date")
    if body.extra_discount and not ctx.can_manage:
        raise HTTPException(403, "Only the owner can give an extra discount")

    if body.plan_id:
        plan = get_owned(ctx, MembershipPlan, body.plan_id, "Plan")
        if not plan.is_active:
            raise HTTPException(409, "That plan is deactivated")
        name, value, unit = plan.name, plan.duration_value, plan.duration_unit
        price, discount, fee, tax_pct = plan.price, plan.discount, plan.joining_fee, plan.tax_percent
    else:
        if not ctx.can_manage or not body.custom_days or body.custom_price is None:
            raise HTTPException(422, "Choose a plan (custom durations need the owner, days and a price)")
        name, value, unit = f"Custom ({body.custom_days} days)", body.custom_days, "DAY"
        price, discount, fee, tax_pct = body.custom_price, Decimal(0), Decimal(0), Decimal(0)

    previous = db.scalar(select(Subscription.id).where(
        Subscription.member_id == member.id, Subscription.status.in_(("ACTIVE", "FROZEN"))).limit(1))
    include_fee = previous is None if body.include_joining_fee is None else body.include_joining_fee
    if body.include_joining_fee is False and previous is None and fee and not ctx.can_manage:
        raise HTTPException(403, "Only the owner can waive the joining fee")
    fee = fee if include_fee else Decimal(0)
    discount += body.extra_discount
    tax, final = rules.price_breakdown(price, discount, fee, tax_pct)

    sub = Subscription(
        business_id=ctx.business_id, member_id=member.id, plan_id=body.plan_id, plan_name=name,
        duration_value=value, duration_unit=unit, original_price=price, joining_fee=fee, discount=discount,
        tax_amount=tax, final_amount=final, status="PENDING_PAYMENT", is_renewal=previous is not None,
        requested_start_date=body.start_date, idempotency_key=body.idempotency_key, created_by=ctx.user.id)
    db.add(sub)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This renewal is already being processed")
    rules.history(db, sub, "CREATED", ctx.user.id, amount=final, start=body.start_date)
    if final == 0:
        if not ctx.can_manage:
            raise HTTPException(403, "Only the owner can grant a free membership")
        rules.activate(db, sub, ctx.today(), ctx.user.id, "no payment due")
    audit(db, ctx.business_id, ctx.user.id, "CREATE", "subscription", sub.id, amount=str(final))
    db.commit()
    return _sub_view(ctx, sub, member)


def _locked(ctx: Ctx, sub_id) -> Subscription:
    return get_owned(ctx, Subscription, sub_id, "Subscription", lock=True)


def _finish(ctx: Ctx, sub: Subscription, action: str, **detail) -> dict:
    audit(ctx.db, ctx.business_id, ctx.user.id, action, "subscription", sub.id, **detail)
    ctx.db.commit()
    return _sub_view(ctx, sub)


@router.post("/subscriptions/{sub_id}/approve")
def approve(sub_id: uuid.UUID, body: ReasonIn, ctx: Ctx = Depends(staff)):
    """Owner override: activate before the money is fully in."""
    sub = _locked(ctx, sub_id)
    if sub.status != "PENDING_PAYMENT":
        raise HTTPException(409, "Subscription is not awaiting payment")
    rules.activate(ctx.db, sub, ctx.today(), ctx.user.id, f"owner approval: {body.reason}")
    return _finish(ctx, sub, "APPROVE_UNPAID", reason=body.reason)


@router.post("/subscriptions/{sub_id}/freeze")
def freeze(sub_id: uuid.UUID, body: ReasonIn, ctx: Ctx = Depends(staff)):
    sub = _locked(ctx, sub_id)
    rules.freeze(ctx.db, sub, ctx.today(), ctx.user.id, body.reason)
    return _finish(ctx, sub, "FREEZE", reason=body.reason)


@router.post("/subscriptions/{sub_id}/resume")
def resume(sub_id: uuid.UUID, ctx: Ctx = Depends(staff)):
    sub = _locked(ctx, sub_id)
    rules.resume(ctx.db, sub, ctx.today(), ctx.user.id)
    return _finish(ctx, sub, "RESUME")


@router.post("/subscriptions/{sub_id}/cancel")
def cancel(sub_id: uuid.UUID, body: ReasonIn, ctx: Ctx = Depends(staff)):
    sub = _locked(ctx, sub_id)
    if sub.status == "CANCELLED":
        raise HTTPException(409, "Already cancelled")
    if (sub.status != "PENDING_PAYMENT" or rules.amount_paid(ctx.db, sub) > 0) and not ctx.can_manage:
        raise HTTPException(403, "Only the owner can cancel a paid or active subscription")
    sub.status = "CANCELLED"
    for payment in ctx.db.scalars(select(Payment).where(
            Payment.subscription_id == sub.id, Payment.status == "PENDING")):
        payment.status = "REJECTED"
    rules.history(ctx.db, sub, "CANCELLED", ctx.user.id, reason=body.reason)
    return _finish(ctx, sub, "CANCEL", reason=body.reason)


@router.post("/subscriptions/{sub_id}/extend")
def extend(sub_id: uuid.UUID, body: ExtendIn, ctx: Ctx = Depends(staff)):
    sub = _locked(ctx, sub_id)
    if sub.status != "ACTIVE":
        raise HTTPException(409, "Only an activated subscription can be extended")
    rules.shift_end(ctx.db, sub, body.days, ctx.user.id, "EXTENDED", reason=body.reason)
    return _finish(ctx, sub, "EXTEND", days=body.days, reason=body.reason)


@router.post("/subscriptions/{sub_id}/adjust-dates")
def adjust_dates(sub_id: uuid.UUID, body: DatesIn, ctx: Ctx = Depends(staff)):
    sub = _locked(ctx, sub_id)
    if sub.status not in ("ACTIVE", "FROZEN"):
        raise HTTPException(409, "Only an activated subscription has dates to adjust")
    if body.expiry_date < body.start_date:
        raise HTTPException(422, "Expiry cannot be before the start date")
    before = {"old_start": str(sub.start_date), "old_expiry": str(sub.expiry_date)}
    sub.start_date, sub.expiry_date = body.start_date, body.expiry_date
    after = {"start": str(sub.start_date), "expiry": str(sub.expiry_date), "reason": body.reason}
    rules.history(ctx.db, sub, "DATES_ADJUSTED", ctx.user.id, **before, **after)
    return _finish(ctx, sub, "ADJUST_DATES", **before, **after)


def _credit(ctx: Ctx, sub: Subscription) -> Decimal:
    """Value of the unused days, never more than was actually paid."""
    today = ctx.today()
    if sub.status != "ACTIVE" or not (sub.start_date <= today <= sub.expiry_date):
        raise HTTPException(409, "Only a current, active membership can change plan")
    total = (sub.expiry_date - sub.start_date).days + 1
    left = (sub.expiry_date - today).days + 1
    value = (sub.final_amount * left / total).quantize(Decimal("0.01"))
    return max(min(value, rules.amount_paid(ctx.db, sub)), Decimal(0))


@router.get("/subscriptions/{sub_id}/credit")
def credit_preview(sub_id: uuid.UUID, ctx: Ctx = Depends(staff)):
    return {"credit": _credit(ctx, get_owned(ctx, Subscription, sub_id, "Subscription"))}


@router.post("/subscriptions/{sub_id}/change-plan", status_code=201)
def change_plan(sub_id: uuid.UUID, body: ChangePlanIn, ctx: Ctx = Depends(staff)):
    """Creates the new plan less a credit. The old one stays in force until the new one is paid."""
    old = _locked(ctx, sub_id)
    existing = ctx.db.scalar(select(Subscription).where(
        Subscription.business_id == ctx.business_id, Subscription.idempotency_key == body.idempotency_key))
    if existing:
        return _sub_view(ctx, existing)
    suggested = _credit(ctx, old)
    others = ctx.db.scalar(select(Subscription.id).where(
        Subscription.member_id == old.member_id, Subscription.id != old.id,
        (Subscription.status == "PENDING_PAYMENT")
        | ((Subscription.status == "ACTIVE") & (Subscription.start_date > old.expiry_date))).limit(1))
    if others:
        raise HTTPException(409, "Cancel the unpaid or queued renewal first")
    plan = get_owned(ctx, MembershipPlan, body.plan_id, "Plan")
    if not plan.is_active:
        raise HTTPException(409, "That plan is deactivated")
    credit = suggested if body.credit is None else body.credit
    if credit > rules.amount_paid(ctx.db, old):
        raise HTTPException(422, "Credit cannot exceed what was paid")
    discount = min(plan.discount + credit, plan.price)
    tax, final = rules.price_breakdown(plan.price, discount, Decimal(0), plan.tax_percent)
    sub = Subscription(
        business_id=ctx.business_id, member_id=old.member_id, plan_id=plan.id, plan_name=plan.name,
        duration_value=plan.duration_value, duration_unit=plan.duration_unit, original_price=plan.price,
        discount=discount, tax_amount=tax, final_amount=final, status="PENDING_PAYMENT", is_renewal=True,
        replaces_id=old.id, idempotency_key=body.idempotency_key, created_by=ctx.user.id)
    ctx.db.add(sub)
    ctx.db.flush()
    rules.history(ctx.db, sub, "PLAN_CHANGE", ctx.user.id, credit=credit, reason=body.reason)
    if final == 0:
        rules.activate(ctx.db, sub, ctx.today(), ctx.user.id, "covered by credit")
    return _finish(ctx, sub, "CHANGE_PLAN", credit=str(credit), reason=body.reason)


# ---- payments -------------------------------------------------------------

def _payment_view(payment: Payment) -> dict:
    return row_dict(payment, exclude=("idempotency_key",))


def _verify(ctx: Ctx, payment: Payment, sub: Subscription) -> None:
    """Count the money: issue a receipt, activate if now fully paid, queue confirmations."""
    db = ctx.db
    gym = db.scalar(select(Business).where(Business.id == ctx.business_id)
                    .with_for_update().execution_options(populate_existing=True))
    gym.receipt_seq += 1
    payment.receipt_number = f"{gym.member_prefix}-R{gym.receipt_seq:05d}"
    payment.status = "VERIFIED"
    payment.verified_by = ctx.user.id
    db.flush()
    member = db.get(Member, payment.member_id)
    notify_member(db, gym, member, "PAYMENT_CONFIRMATION", sub, payment.amount, f"payment:{payment.id}")
    if sub.status == "PENDING_PAYMENT" and rules.amount_paid(db, sub) >= sub.final_amount:
        rules.activate(db, sub, ctx.today(), ctx.user.id)
        notify_member(db, gym, member, "MEMBERSHIP_ACTIVATED", sub, dedupe_key=f"activated:{sub.id}")


@router.get("/payments")
def list_payments(status: str = "", limit: int = Query(200, ge=1, le=1000), ctx: Ctx = Depends(staff)):
    query = (select(Payment, Member).join(Member, Member.id == Payment.member_id)
             .where(Payment.business_id == ctx.business_id, rules.NOT_FULLY_REFUNDED)
             .order_by(Payment.created_at.desc()))
    if status:
        query = query.where(Payment.status == status)
    return [{**_payment_view(p), "member_name": m.full_name, "member_code": m.member_code}
            for p, m in ctx.db.execute(query.limit(limit))]


@router.post("/payments", status_code=201)
def record_payment(body: PaymentIn, response: Response, ctx: Ctx = Depends(staff)):
    db = ctx.db
    sub = _locked(ctx, body.subscription_id)  # serialises concurrent payments
    existing = db.scalar(select(Payment).where(
        Payment.business_id == ctx.business_id, Payment.idempotency_key == body.idempotency_key))
    if existing:
        if existing.subscription_id != sub.id or existing.amount != body.amount:
            raise HTTPException(409, "This request key was already used for a different payment")
        response.status_code = 200
        return _payment_view(existing)
    if sub.status == "CANCELLED":
        raise HTTPException(409, "That subscription is cancelled")
    reserved = sum((p.amount for p in db.scalars(select(Payment).where(
        Payment.subscription_id == sub.id, Payment.status == "PENDING"))), Decimal(0))
    remaining = sub.final_amount - rules.amount_paid(db, sub) - reserved
    if body.amount > remaining:
        raise HTTPException(409, f"Amount exceeds the outstanding balance of {max(remaining, 0)}")
    reference = (body.transaction_reference or "").strip() or None
    if body.method != "CASH" and not reference:
        raise HTTPException(422, "Enter the transaction reference for non-cash payments")
    payment = Payment(
        business_id=ctx.business_id, member_id=sub.member_id, subscription_id=sub.id, amount=body.amount,
        payment_date=ctx.today(), method=body.method, transaction_reference=reference, status="PENDING",
        received_by=ctx.user.id, notes=body.notes, idempotency_key=body.idempotency_key)
    db.add(payment)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This transaction reference has already been recorded")
    if body.method == "CASH" or body.funds_confirmed:
        _verify(ctx, payment, sub)
    audit(db, ctx.business_id, ctx.user.id, "RECORD_PAYMENT", "payment", payment.id,
          amount=str(body.amount), status=payment.status)
    db.commit()
    return _payment_view(payment)


@router.post("/payments/{payment_id}/{decision}")
def decide_payment(payment_id: uuid.UUID, decision: str, ctx: Ctx = Depends(staff)):
    if decision not in ("verify", "reject"):
        raise HTTPException(404, "Unknown action")
    found = get_owned(ctx, Payment, payment_id, "Payment")
    sub = _locked(ctx, found.subscription_id)
    payment = get_owned(ctx, Payment, payment_id, "Payment", lock=True)
    if payment.status != "PENDING":
        raise HTTPException(409, "This payment has already been processed")
    if decision == "verify":
        _verify(ctx, payment, sub)
    else:
        payment.status = "REJECTED"
    audit(ctx.db, ctx.business_id, ctx.user.id, decision.upper() + "_PAYMENT", "payment", payment.id)
    ctx.db.commit()
    return _payment_view(payment)


@router.post("/payments/{payment_id}/refunds/new", status_code=201)
def refund(payment_id: uuid.UUID, body: RefundIn, ctx: Ctx = Depends(staff)):
    """Records money returned to a member. It does not move money or cancel the membership."""
    payment = get_owned(ctx, Payment, payment_id, "Payment", lock=True)
    if payment.status != "VERIFIED":
        raise HTTPException(409, "Only verified payments can be refunded")
    already = sum((a.amount for a in ctx.db.scalars(select(PaymentAdjustment).where(
        PaymentAdjustment.payment_id == payment.id))), Decimal(0))
    if body.amount > payment.amount - already:
        raise HTTPException(409, "Refund exceeds what is left of this payment")
    ctx.db.add(PaymentAdjustment(business_id=ctx.business_id, payment_id=payment.id, amount=body.amount,
                                 reason=body.reason, adjustment_date=ctx.today(), performed_by=ctx.user.id))
    audit(ctx.db, ctx.business_id, ctx.user.id, "REFUND", "payment", payment.id,
          amount=str(body.amount), reason=body.reason)
    ctx.db.commit()
    return {"refunded": already + body.amount}


def build_receipt(ctx: Ctx, payment: Payment) -> bytes:
    if payment.status != "VERIFIED":
        raise HTTPException(409, "A receipt is issued once the payment is verified")
    sub = ctx.db.get(Subscription, payment.subscription_id)
    member = ctx.db.get(Member, payment.member_id)
    settings = ctx.db.scalar(select(BusinessSettings).where(BusinessSettings.business_id == ctx.business_id))
    balance = max(sub.final_amount - rules.amount_paid(ctx.db, sub), Decimal(0))
    return receipt_pdf(ctx.business, settings, member, sub, payment, balance)


@router.get("/payments/{payment_id}/receipt.pdf")
def receipt(payment_id: uuid.UUID, ctx: Ctx = Depends(staff)):
    payment = get_owned(ctx, Payment, payment_id, "Payment")
    pdf = build_receipt(ctx, payment)
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{payment.receipt_number}.pdf"'})
