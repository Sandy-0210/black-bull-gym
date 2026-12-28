"""The member's own portal."""
import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select

from ..deps import Ctx, get_owned, require
from ..models import Member, Payment, Subscription, utcnow
from ..schemas import ConsentIn
from ..services.common import audit
from ..services.subscriptions import NOT_FULLY_REFUNDED, amount_paid, effective_status
from .memberships import receipt

router = APIRouter()
member_only = require("MEMBER")


# ---- member portal ---------------------------------------------------------

def _self(ctx: Ctx) -> Member:
    member = ctx.db.scalar(select(Member).where(
        Member.business_id == ctx.business_id, Member.user_id == ctx.user.id))
    if not member:
        raise HTTPException(404, "No membership is linked to this login")
    return member


@router.get("/me/overview")
def overview(ctx: Ctx = Depends(member_only)):
    member, db, today = _self(ctx), ctx.db, ctx.today()
    subs = db.scalars(select(Subscription).where(Subscription.member_id == member.id)
                      .order_by(Subscription.created_at.desc())).all()
    final = max((s.expiry_date for s in subs if s.status in ("ACTIVE", "FROZEN")), default=None)
    return {
        "member": {k: getattr(member, k) for k in (
            "full_name", "member_code", "phone", "email", "registration_date", "whatsapp_opt_in", "marketing_opt_in")},
        "expiry_date": final, "remaining_days": (final - today).days if final else None,
        "subscriptions": [{
            "id": s.id, "plan_name": s.plan_name, "start_date": s.start_date, "expiry_date": s.expiry_date,
            "status": effective_status(s, today), "final_amount": s.final_amount,
            "balance": 0 if s.status == "CANCELLED" else max(s.final_amount - amount_paid(db, s), Decimal(0)),
        } for s in subs],
        "payments": [{k: getattr(p, k) for k in ("id", "payment_date", "amount", "method", "status", "receipt_number")}
                     for p in db.scalars(select(Payment).where(Payment.member_id == member.id, NOT_FULLY_REFUNDED)
                                         .order_by(Payment.created_at.desc()))],
    }


@router.get("/me/payments/{payment_id}/receipt.pdf")
def own_receipt(payment_id: uuid.UUID, ctx: Ctx = Depends(member_only)) -> Response:
    if get_owned(ctx, Payment, payment_id, "Payment").member_id != _self(ctx).id:
        raise HTTPException(404, "Payment not found")
    return receipt(payment_id, ctx)


@router.put("/me/consent", status_code=204)
def consent(body: ConsentIn, ctx: Ctx = Depends(member_only)):
    member = _self(ctx)
    if body.whatsapp_opt_in != member.whatsapp_opt_in:
        member.whatsapp_opt_in = body.whatsapp_opt_in
        if body.whatsapp_opt_in:
            member.whatsapp_opt_in_at, member.whatsapp_opt_out_at = utcnow(), None
        else:
            member.whatsapp_opt_out_at = utcnow()
    member.marketing_opt_in = body.marketing_opt_in and body.whatsapp_opt_in
    audit(ctx.db, ctx.business_id, ctx.user.id, "CONSENT", "member", member.id,
          whatsapp=member.whatsapp_opt_in, marketing=member.marketing_opt_in)
    ctx.db.commit()
