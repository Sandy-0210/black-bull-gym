import csv
import io
import uuid
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response, UploadFile
from sqlalchemy import func, or_, select

from ..config import get_settings
from ..deps import Ctx, get_owned, owner, staff
from ..models import (
    Business, BusinessSettings, Member, Payment, Subscription, SubscriptionHistory, User,
    WhatsAppMessage, utcnow,
)
from ..schemas import LoginCreateIn, MemberIn
from ..db import set_tenant
from ..services.onboarding import create_user
from ..services.common import audit, csv_safe, normalize_phone, row_dict
from ..services.subscriptions import NOT_FULLY_REFUNDED, amount_paid, effective_status

router = APIRouter(prefix="/members", tags=["members"])
# Permanently removed members keep an anonymous row so their payments still add up, but are never listed.
LISTED = Member.phone.not_like("erased-%")


def soon_days(ctx: Ctx) -> int:
    return ctx.db.scalar(select(BusinessSettings.expiring_soon_days).where(
        BusinessSettings.business_id == ctx.business_id)) or 7


def member_view(ctx: Ctx, member: Member) -> dict:
    data = row_dict(member, exclude=("medical_notes", "medical_consent_at", "photo_path"))
    data["has_photo"] = bool(member.photo_path)
    data["has_login"] = data.pop("user_id") is not None
    if ctx.is_owner:
        data["medical_notes"] = member.medical_notes
        data["medical_consent"] = member.medical_consent_at is not None
    return data


def current_subscription(subs: list[Subscription], today):
    """The one covering today, else a frozen/future one, else unpaid, else the most recent."""
    live = [s for s in subs if s.status == "ACTIVE" and s.start_date <= today <= s.expiry_date]
    if live:
        return live[0]
    for wanted in ("FROZEN", "ACTIVE", "PENDING_PAYMENT", "CANCELLED"):
        found = [s for s in subs if s.status == wanted
                 and (wanted != "ACTIVE" or s.start_date > today)]
        if found and wanted != "CANCELLED":
            return found[0]
    past = sorted((s for s in subs if s.status == "ACTIVE"), key=lambda s: s.expiry_date, reverse=True)
    return past[0] if past else (subs[0] if subs else None)


def summaries(ctx: Ctx, members: list[Member]) -> list[dict]:
    today, soon = ctx.today(), soon_days(ctx)
    by_member: dict = {}
    for sub in ctx.db.scalars(select(Subscription).where(
            Subscription.business_id == ctx.business_id,
            Subscription.member_id.in_([m.id for m in members])).order_by(Subscription.created_at.desc())):
        by_member.setdefault(sub.member_id, []).append(sub)
    result = []
    for member in members:
        subs = by_member.get(member.id, [])
        sub = current_subscription(subs, today)
        final = max((s.expiry_date for s in subs if s.status in ("ACTIVE", "FROZEN")), default=None)
        status = effective_status(sub, today, soon) if sub else "NONE"
        if status == "EXPIRING_SOON" and final and (final - today).days > soon:
            status = "ACTIVE"  # already renewed
        if not member.is_active:
            status = "DEACTIVATED"
        result.append({**member_view(ctx, member), "status": status,
                       "plan_name": sub.plan_name if sub else None, "plan_id": sub.plan_id if sub else None,
                       "expiry_date": final or (sub.expiry_date if sub else None)})
    return result


@router.get("")
def list_members(q: str = "", status: str = "", plan_id: uuid.UUID | None = None,
                 limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                 ctx: Ctx = Depends(staff)):
    query = select(Member).where(Member.business_id == ctx.business_id, LISTED).order_by(Member.member_code.desc())
    if status != "DEACTIVATED":
        query = query.where(Member.is_active)  # removed members only show under their own filter
    if q.strip():
        term = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{term}%"
        query = query.where(or_(*(c.ilike(like, escape="\\")
                                  for c in (Member.full_name, Member.phone, Member.member_code))))
    if not status and not plan_id:
        total = ctx.db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
        return {"total": total, "items": summaries(ctx, ctx.db.scalars(query.limit(limit).offset(offset)).all())}
    # Status is derived from dates, so filter after computing it (fine for a single gym's size).
    items = summaries(ctx, ctx.db.scalars(query).all())
    items = [i for i in items if (not status or i["status"] == status) and (not plan_id or i["plan_id"] == plan_id)]
    return {"total": len(items), "items": items[offset:offset + limit]}


def _apply(ctx: Ctx, member: Member, body: MemberIn) -> None:
    region = ctx.business.country_code
    member.phone = normalize_phone(body.phone, region)
    member.whatsapp_number = normalize_phone(body.whatsapp_number or body.phone, region)
    clash = ctx.db.scalar(select(Member).where(
        Member.business_id == ctx.business_id, Member.phone == member.phone,
        Member.id != (member.id or uuid.uuid4())))
    if clash:
        hint = "" if clash.is_active else " (removed). Restore them from Members > Removed"
        raise HTTPException(409, f"This phone number is already registered to {clash.member_code}{hint}")
    for field in ("full_name", "email", "date_of_birth", "gender", "address", "emergency_contact", "admin_notes",
                  "marketing_opt_in"):
        setattr(member, field, getattr(body, field))
    if ctx.is_owner and body.medical_notes is not None:
        if body.medical_notes and not body.medical_consent:
            raise HTTPException(422, "Record the member's consent before saving medical notes")
        member.medical_notes = body.medical_notes
        member.medical_consent_at = (member.medical_consent_at or utcnow()) if body.medical_notes else None
    if body.whatsapp_opt_in != bool(member.whatsapp_opt_in):
        member.whatsapp_opt_in = body.whatsapp_opt_in
        if body.whatsapp_opt_in:
            member.whatsapp_opt_in_at, member.whatsapp_opt_out_at = utcnow(), None
        else:
            member.whatsapp_opt_out_at = utcnow()
        audit(ctx.db, ctx.business_id, ctx.user.id, "OPT_IN" if body.whatsapp_opt_in else "OPT_OUT",
              "member", member.id or "")


@router.post("", status_code=201)
def create_member(body: MemberIn, ctx: Ctx = Depends(staff)):
    # Lock the gym row so two receptionists cannot be issued the same member ID.
    gym = ctx.db.scalar(select(Business).where(Business.id == ctx.business_id)
                        .with_for_update().execution_options(populate_existing=True))
    member = Member(business_id=gym.id, registration_date=ctx.today(), whatsapp_opt_in=False)
    _apply(ctx, member, body)
    gym.member_seq += 1
    member.member_code = f"{gym.member_prefix}{gym.member_seq:04d}"
    ctx.db.add(member)
    ctx.db.flush()
    audit(ctx.db, gym.id, ctx.user.id, "CREATE", "member", member.id)
    ctx.db.commit()
    return member_view(ctx, member)


@router.get("/export.csv")
def export_members(ctx: Ctx = Depends(owner)):
    rows = summaries(ctx, ctx.db.scalars(select(Member).where(Member.business_id == ctx.business_id, LISTED)
                                         .order_by(Member.member_code)).all())
    out = io.StringIO()
    writer = csv.writer(out)
    columns = ["member_code", "full_name", "phone", "email", "registration_date", "status", "plan_name", "expiry_date"]
    writer.writerow(columns)
    for row in rows:
        writer.writerow([csv_safe(row[c]) for c in columns])
    audit(ctx.db, ctx.business_id, ctx.user.id, "EXPORT", "member", count=len(rows))
    ctx.db.commit()
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="members.csv"'})


def _counts_as_paid(sub: Subscription, subs: list[Subscription]) -> bool:
    """Cancelled money is left out, unless a plan change carried it over to a membership that still counts."""
    return sub.status != "CANCELLED" or any(
        new.replaces_id == sub.id and new.activated_at and _counts_as_paid(new, subs) for new in subs)


@router.get("/{member_id}")
def profile(member_id: uuid.UUID, ctx: Ctx = Depends(staff)):
    member = get_owned(ctx, Member, member_id, "Member")
    db, today, soon = ctx.db, ctx.today(), soon_days(ctx)
    subs = db.scalars(select(Subscription).where(Subscription.member_id == member.id)
                      .order_by(Subscription.created_at.desc())).all()
    sub_views, outstanding = [], 0
    for sub in subs:
        paid = amount_paid(db, sub)
        balance = 0 if sub.status == "CANCELLED" else max(sub.final_amount - paid, 0)
        outstanding += balance
        sub_views.append({**row_dict(sub), "effective_status": effective_status(sub, today, soon),
                          "paid": paid, "balance": balance})
    payments = db.scalars(select(Payment).where(Payment.member_id == member.id, NOT_FULLY_REFUNDED)
                          .order_by(Payment.created_at.desc())).all()
    messages = db.scalars(select(WhatsAppMessage).where(WhatsAppMessage.member_id == member.id)
                          .order_by(WhatsAppMessage.created_at.desc()).limit(50)).all()
    events = db.scalars(select(SubscriptionHistory)
                        .where(SubscriptionHistory.subscription_id.in_([s.id for s in subs]))
                        .order_by(SubscriptionHistory.created_at.desc())).all()
    summary = summaries(ctx, [member])[0]
    current = current_subscription(list(subs), today)
    return {
        "member": summary,
        "current": next((s for s in sub_views if current and s["id"] == current.id), None),
        "remaining_days": max((summary["expiry_date"] - today).days, 0) if summary["expiry_date"] else None,
        "subscriptions": sub_views, "history": [row_dict(e) for e in events],
        "payments": [row_dict(p, exclude=("idempotency_key",)) for p in payments],
        "total_paid": sum((view["paid"] for sub, view in zip(subs, sub_views) if _counts_as_paid(sub, subs)), 0), "outstanding": outstanding,
        "messages": [row_dict(m) for m in messages],
    }


@router.put("/{member_id}")
def update_member(member_id: uuid.UUID, body: MemberIn, ctx: Ctx = Depends(staff)):
    member = get_owned(ctx, Member, member_id, "Member")
    _apply(ctx, member, body)
    audit(ctx.db, ctx.business_id, ctx.user.id, "UPDATE", "member", member.id)
    ctx.db.commit()
    return member_view(ctx, member)


@router.post("/{member_id}/login", status_code=201)
def create_login(member_id: uuid.UUID, body: LoginCreateIn, ctx: Ctx = Depends(owner)):
    member = get_owned(ctx, Member, member_id, "Member", lock=True)
    if member.user_id:
        raise HTTPException(409, "This member already has a login")
    set_tenant(ctx.db, ctx.business_id, bypass=True)  # email uniqueness is platform-wide
    user = create_user(ctx.db, ctx.business_id, body.email, member.full_name, "MEMBER",
                       body.password, body.supabase_user_id)
    member.user_id = user.id
    audit(ctx.db, ctx.business_id, ctx.user.id, "CREATE_LOGIN", "member", member.id)
    ctx.db.commit()


@router.post("/{member_id}/erase", status_code=204)
def erase(member_id: uuid.UUID, ctx: Ctx = Depends(owner)):
    """Retention: remove personal data but keep the financial records. Cannot be undone."""
    member = get_owned(ctx, Member, member_id, "Member", lock=True)
    if member.is_active:
        raise HTTPException(409, "Deactivate the member first")
    if member.photo_path and not get_settings().supabase_service_role_key:
        (Path(get_settings().upload_dir) / member.photo_path).unlink(missing_ok=True)
    elif member.photo_path:
        url, headers = _storage(member.photo_path)
        httpx.delete(url, headers=headers, timeout=30)
    if member.user_id:
        user = ctx.db.get(User, member.user_id)
        user.is_active, user.full_name, user.email = False, "Erased member", f"erased-{user.id}@invalid.example"
        user.token_version += 1
    for message in ctx.db.scalars(select(WhatsAppMessage).where(WhatsAppMessage.member_id == member.id)):
        message.body, message.params, message.to_number = "[erased]", [], ""
        if message.status == "QUEUED":
            message.status = "SKIPPED"
    member.full_name, member.phone, member.whatsapp_number = "Erased member", f"erased-{member.member_code}", ""
    member.email = member.date_of_birth = member.gender = member.photo_path = member.medical_consent_at = None
    member.address = member.emergency_contact = member.admin_notes = member.medical_notes = ""
    member.whatsapp_opt_in = member.marketing_opt_in = False
    audit(ctx.db, ctx.business_id, ctx.user.id, "ERASE", "member", member.id)
    ctx.db.commit()


@router.post("/{member_id}/{action}", status_code=204)
def set_active(member_id: uuid.UUID, action: str, ctx: Ctx = Depends(owner)):
    """Removing a member hides them but keeps their financial history, and can be undone."""
    if action not in ("deactivate", "reactivate"):
        raise HTTPException(404, "Unknown action")
    member = get_owned(ctx, Member, member_id, "Member")
    if member.phone.startswith("erased-"):
        raise HTTPException(409, "This member was permanently removed")
    member.is_active = action == "reactivate"
    if member.user_id:
        user = ctx.db.get(User, member.user_id)
        user.is_active = member.is_active
        user.token_version += 1
    if not member.is_active:
        for message in ctx.db.scalars(select(WhatsAppMessage).where(
                WhatsAppMessage.member_id == member.id, WhatsAppMessage.status == "QUEUED")):
            message.status = "SKIPPED"
    audit(ctx.db, ctx.business_id, ctx.user.id, action.upper(), "member", member.id)
    ctx.db.commit()


PHOTO_TYPES = {b"\xff\xd8\xff": ("jpg", "image/jpeg"), b"\x89PNG\r\n\x1a\n": ("png", "image/png")}


def _storage(path: str):
    s = get_settings()
    url = f"{s.supabase_url.rstrip('/')}/storage/v1/object/{s.supabase_storage_bucket}/{path}"
    return url, {"Authorization": f"Bearer {s.supabase_service_role_key}", "apikey": s.supabase_service_role_key}


@router.put("/{member_id}/photo/upload", status_code=204)
def upload_photo(member_id: uuid.UUID, file: UploadFile, ctx: Ctx = Depends(staff)):
    member = get_owned(ctx, Member, member_id, "Member")
    data = file.file.read(3 * 1024 * 1024 + 1)
    if len(data) > 3 * 1024 * 1024:
        raise HTTPException(413, "Photo must be under 3 MB")
    kind = next((v for magic, v in PHOTO_TYPES.items() if data.startswith(magic)), None)
    if not kind:
        raise HTTPException(415, "Upload a JPEG or PNG image")
    path = f"{ctx.business_id}/{member.id}.{kind[0]}"  # never uses the client's file name
    s = get_settings()
    if s.supabase_service_role_key:
        url, headers = _storage(path)
        response = httpx.post(url, content=data, timeout=30,
                              headers={**headers, "Content-Type": kind[1], "x-upsert": "true"})
        if not response.is_success:
            raise HTTPException(502, "Photo storage failed")
    else:
        target = Path(s.upload_dir) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    member.photo_path = path
    ctx.db.commit()


@router.get("/{member_id}/photo")
def photo(member_id: uuid.UUID, ctx: Ctx = Depends(staff)):
    member = get_owned(ctx, Member, member_id, "Member")
    if not member.photo_path:
        raise HTTPException(404, "No photo")
    media = "image/png" if member.photo_path.endswith("png") else "image/jpeg"
    s = get_settings()
    if s.supabase_service_role_key:
        url, headers = _storage(member.photo_path)
        response = httpx.get(url, headers=headers, timeout=30)
        if not response.is_success:
            raise HTTPException(404, "No photo")
        return Response(response.content, media_type=media)
    return Response((Path(s.upload_dir) / member.photo_path).read_bytes(), media_type=media)
