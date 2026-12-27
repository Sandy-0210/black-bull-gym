import hashlib
import hmac
import json
import uuid
from datetime import timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..config import get_settings
from ..db import get_db, set_tenant
from ..deps import Ctx, get_owned, owner, staff
from ..models import (
    BusinessSettings, Member, Notification, Payment, ReminderSchedule, Subscription, WhatsAppMessage, WhatsAppSettings,
    WhatsAppTemplate, WhatsAppWebhookEvent, utcnow,
)
from ..schemas import BroadcastIn, CustomMessageIn, ScheduleIn, SendIn, TemplateIn, TestSendIn, WhatsAppSettingsIn
from ..security import RateLimiter, decrypt, encrypt
from ..services import clipboard
from ..services.common import audit, normalize_phone, row_dict
from ..services.reminders import queue_for_business
from ..services.whatsapp import build_message
from .memberships import build_receipt

router = APIRouter(prefix="/whatsapp", tags=["whatsapp"])
send_limit = RateLimiter(limit=20, seconds=60)


def _config(ctx: Ctx) -> WhatsAppSettings:
    row = ctx.db.scalar(select(WhatsAppSettings).where(WhatsAppSettings.business_id == ctx.business_id))
    if row is None:
        row = WhatsAppSettings(business_id=ctx.business_id, phone_number_id="", waba_id="", api_version="v23.0",
                               access_token_enc="", app_secret_enc="", verify_token="", is_enabled=False)
        ctx.db.add(row)
        ctx.db.flush()
    return row


def _settings_view(ctx: Ctx, row: WhatsAppSettings) -> dict:
    # Secrets are write-only: the browser only learns whether one is stored.
    data = row_dict(row, exclude=("access_token_enc", "app_secret_enc"))
    data["has_access_token"] = bool(row.access_token_enc)
    data["has_app_secret"] = bool(row.app_secret_enc)
    data["webhook_path"] = f"/whatsapp/webhook/{ctx.business_id}"
    return data


@router.get("/settings")
def read_settings(ctx: Ctx = Depends(owner)):
    view = _settings_view(ctx, _config(ctx))
    ctx.db.commit()
    return view


@router.put("/settings")
def save_settings(body: WhatsAppSettingsIn, ctx: Ctx = Depends(owner)):
    row = _config(ctx)
    for key in ("phone_number_id", "waba_id", "api_version", "verify_token", "is_enabled"):
        setattr(row, key, getattr(body, key))
    if body.access_token is not None:
        row.access_token_enc = encrypt(body.access_token.strip())
    if body.app_secret is not None:
        row.app_secret_enc = encrypt(body.app_secret.strip())
    audit(ctx.db, ctx.business_id, ctx.user.id, "UPDATE", "whatsapp_settings", row.id)
    ctx.db.commit()
    return _settings_view(ctx, row)


@router.get("/templates")
def templates(ctx: Ctx = Depends(staff)):
    return [row_dict(t) for t in ctx.db.scalars(select(WhatsAppTemplate).where(
        WhatsAppTemplate.business_id == ctx.business_id).order_by(WhatsAppTemplate.key))]


@router.put("/templates/{template_id}")
def save_template(template_id: uuid.UUID, body: TemplateIn, ctx: Ctx = Depends(owner)):
    template = get_owned(ctx, WhatsAppTemplate, template_id, "Template")
    for key, value in body.model_dump().items():
        setattr(template, key, value)
    audit(ctx.db, ctx.business_id, ctx.user.id, "UPDATE", "whatsapp_template", template.id)
    ctx.db.commit()
    return row_dict(template)


@router.get("/schedules")
def schedules(ctx: Ctx = Depends(owner)):
    return [row_dict(s) for s in ctx.db.scalars(select(ReminderSchedule).where(
        ReminderSchedule.business_id == ctx.business_id).order_by(ReminderSchedule.days_before.desc()))]


@router.put("/schedules")
def save_schedules(body: list[ScheduleIn], ctx: Ctx = Depends(owner)):
    if len(body) > 15 or len({s.days_before for s in body}) != len(body):
        raise HTTPException(422, "Use up to 15 schedules with different day offsets")
    for item in body:
        get_owned(ctx, WhatsAppTemplate, item.template_id, "Template")
    for row in ctx.db.scalars(select(ReminderSchedule).where(ReminderSchedule.business_id == ctx.business_id)):
        ctx.db.delete(row)
    ctx.db.flush()
    ctx.db.add_all(ReminderSchedule(business_id=ctx.business_id, **item.model_dump()) for item in body)
    audit(ctx.db, ctx.business_id, ctx.user.id, "UPDATE", "reminder_schedules",
          days=[s.days_before for s in body])
    ctx.db.commit()
    return schedules(ctx)


@router.get("/messages")
def messages(status: str = "", limit: int = Query(200, ge=1, le=1000), ctx: Ctx = Depends(staff)):
    query = (select(WhatsAppMessage, Member).outerjoin(Member, Member.id == WhatsAppMessage.member_id)
             .where(WhatsAppMessage.business_id == ctx.business_id)
             .order_by(WhatsAppMessage.created_at.desc()))
    if status:
        query = query.where(WhatsAppMessage.status == status)
    return [{**row_dict(msg), "member_name": m.full_name if m else "Test message"}
            for msg, m in ctx.db.execute(query.limit(limit))]


def _template(ctx: Ctx, key: str) -> WhatsAppTemplate:
    row = ctx.db.scalar(select(WhatsAppTemplate).where(
        WhatsAppTemplate.business_id == ctx.business_id, WhatsAppTemplate.key == key))
    if not row:
        raise HTTPException(404, "Template not found")
    return row


def _require_connected(ctx: Ctx) -> None:
    """Refuse to queue what can only fail because automatic sending was never connected."""
    if get_settings().whatsapp_dry_run:
        return
    row = _config(ctx)
    if not (row.is_enabled and row.phone_number_id and row.access_token_enc):
        raise HTTPException(409, "Automatic sending is not connected yet. Use “Open in WhatsApp”, or add your "
                                 "Meta access token under WhatsApp Reminders → Connection.")


# Days left for which each reminder's wording is true.
REMINDER_FITS = {
    "REMINDER_7_DAYS": lambda days: days >= 0,
    "REMINDER_3_DAYS": lambda days: days == 3,
    "REMINDER_1_DAY": lambda days: days == 1,
    "REMINDER_EXPIRY_DAY": lambda days: days == 0,
    "REMINDER_EXPIRED": lambda days: days < 0,
}


def _member_message(ctx: Ctx, body: SendIn):
    member = get_owned(ctx, Member, body.member_id, "Member")
    if not member.whatsapp_opt_in:
        raise HTTPException(409, "This member has not opted in to WhatsApp messages")
    sub = ctx.db.scalar(select(Subscription).where(
        Subscription.member_id == member.id, Subscription.status == "ACTIVE")
        .order_by(Subscription.expiry_date.desc()).limit(1))
    template = _template(ctx, body.template_key)
    if not sub and {"expiry_date", "plan_name", "start_date", "end_date", "duration"} & set(template.variables):
        raise HTTPException(409, "This member has no membership to mention in that message")
    if {"amount", "offer"} & set(template.variables):
        raise HTTPException(409, "That message type is not sent from here")
    fits = REMINDER_FITS.get(template.key)
    if fits and sub and sub.expiry_date and not fits((sub.expiry_date - ctx.today()).days):
        raise HTTPException(409, f"That reminder does not match: the membership expiry date is {sub.expiry_date:%d %b %Y}")
    return member, template, build_message(ctx.business, template, member, member.whatsapp_number, sub)


@router.post("/send", status_code=202)
def send(body: SendIn, ctx: Ctx = Depends(staff)):
    send_limit.check(str(ctx.business_id))
    _require_connected(ctx)
    member, template, message = _member_message(ctx, body)
    ctx.db.add(message)
    audit(ctx.db, ctx.business_id, ctx.user.id, "MANUAL_SEND", "member", member.id, template=template.key)
    ctx.db.commit()
    return {"id": message.id, "status": message.status}


@router.post("/link")
def whatsapp_link(body: SendIn, ctx: Ctx = Depends(staff)):
    """Official "click to chat" link: WhatsApp opens with the text filled in and staff press send."""
    member, template, message = _member_message(ctx, body)
    message.status = "MANUAL"
    ctx.db.add(message)
    audit(ctx.db, ctx.business_id, ctx.user.id, "OPEN_CHAT", "member", member.id, template=template.key)
    ctx.db.commit()
    return {"url": _chat_url(member.whatsapp_number, message.body)}


def _chat_url(number: str, text: str) -> str:
    # Not wa.me: its redirect turns emojis into "\ufffd".
    return f"https://api.whatsapp.com/send?phone={number.lstrip('+')}&text={quote(text)}"


@router.post("/messages/{message_id}/open")
def open_message(message_id: uuid.UUID, ctx: Ctx = Depends(staff)):
    """Send a waiting message by hand from the gym's own WhatsApp."""
    message = get_owned(ctx, WhatsAppMessage, message_id, "Message", lock=True)
    if message.status not in ("TO_SEND", "FAILED"):
        raise HTTPException(409, "This message is not waiting to be sent")
    if message.member_id:
        member = get_owned(ctx, Member, message.member_id, "Member")
        promo = message.template_key in ("PROMOTION", "CUSTOM_OFFER")
        if not member.whatsapp_opt_in or (promo and not member.marketing_opt_in):
            raise HTTPException(409, "This member has not agreed to receive this message")
    created = message.created_at
    created = created if created.tzinfo else created.replace(tzinfo=timezone.utc)
    if message.template_key.startswith("REMINDER_") and created.astimezone(ZoneInfo(ctx.business.timezone)).date() != ctx.today():
        raise HTTPException(409, "This reminder is from an earlier day, so its wording may be wrong. "
                                 "Open the member and send a current one.")
    message.status, message.error = "MANUAL", None
    audit(ctx.db, ctx.business_id, ctx.user.id, "OPEN_CHAT", "whatsapp_message", message.id)
    ctx.db.commit()
    return {"url": _chat_url(message.to_number, message.body)}


@router.post("/bill/{payment_id}")
def bill_message(payment_id: uuid.UUID, request: Request, preview: bool = False, ctx: Ctx = Depends(staff)):
    """Chat link to go with a bill PDF that staff attach by hand (a chat link cannot carry a file)."""
    payment = get_owned(ctx, Payment, payment_id, "Payment")
    if payment.status != "VERIFIED":
        raise HTTPException(409, "A bill is issued once the payment is verified")
    member = get_owned(ctx, Member, payment.member_id, "Member")
    if not member.whatsapp_opt_in:
        raise HTTPException(409, "This member has not opted in to WhatsApp messages")
    sub = ctx.db.get(Subscription, payment.subscription_id)
    key = "MEMBERSHIP_ACTIVATED" if sub.status == "ACTIVE" else "PAYMENT_CONFIRMATION"
    message = build_message(ctx.business, _template(ctx, key), member, member.whatsapp_number, sub,
                            amount=payment.amount)
    message.body += f"\n\nYour bill {payment.receipt_number} is attached."
    gym_settings = ctx.db.scalar(select(BusinessSettings).where(BusinessSettings.business_id == ctx.business_id))
    if gym_settings and gym_settings.instagram_url:
        message.body += f"\n\nFollow us on Instagram: {gym_settings.instagram_url}"
    filename = f"{payment.receipt_number}.pdf"
    if preview:  # what the browser needs to share the PDF itself; nothing is recorded
        return {"text": message.body, "filename": filename}
    message.status = "MANUAL"
    # The same news is then not left waiting in the "To send" list.
    waiting = ["TO_SEND", "FAILED"]
    row = _config(ctx)
    if not (row.is_enabled and row.access_token_enc):
        waiting.append("QUEUED")
    for other in ctx.db.scalars(select(WhatsAppMessage).where(
            WhatsAppMessage.business_id == ctx.business_id, WhatsAppMessage.member_id == member.id,
            WhatsAppMessage.template_key.in_(["MEMBERSHIP_ACTIVATED", "PAYMENT_CONFIRMATION"]),
            WhatsAppMessage.status.in_(waiting))):
        other.status, other.error = "SKIPPED", "Sent with the bill"
    ctx.db.add(message)
    audit(ctx.db, ctx.business_id, ctx.user.id, "SEND_BILL", "payment", payment.id)
    pdf = build_receipt(ctx, payment)
    url = _chat_url(member.whatsapp_number, message.body)
    ctx.db.commit()
    # Writing to the clipboard only makes sense for someone sitting at the machine running the API.
    s = get_settings()
    local = (s.auth_mode == "local" and s.app_env != "production"
             and request.client is not None and request.client.host in ("127.0.0.1", "::1", "testclient"))
    return {"url": url, "filename": filename, "copied": local and clipboard.copy_file(pdf, filename)}


@router.post("/custom", status_code=201)
def custom_message(body: CustomMessageIn, ctx: Ctx = Depends(owner)):
    """A one-off message for staff to send by hand, to every member who agreed to receive it."""
    send_limit.check(str(ctx.business_id))
    query = select(Member).where(Member.business_id == ctx.business_id, Member.is_active, Member.whatsapp_opt_in)
    if body.audience == "OFFER":
        query = query.where(Member.marketing_opt_in)
    key = "CUSTOM_OFFER" if body.audience == "OFFER" else "CUSTOM"
    for old in ctx.db.scalars(select(WhatsAppMessage).where(
            WhatsAppMessage.business_id == ctx.business_id, WhatsAppMessage.status == "TO_SEND",
            WhatsAppMessage.template_key.in_(["CUSTOM", "CUSTOM_OFFER"]))):
        old.status, old.error = "SKIPPED", "Replaced by a newer message"
    rows = []
    for member in ctx.db.scalars(query.order_by(Member.full_name)).all():
        message = WhatsAppMessage(
            business_id=ctx.business_id, member_id=member.id, template_key=key, template_name="custom",
            language="en", to_number=member.whatsapp_number, params=[],
            body=body.text.strip().replace("{name}", member.full_name), status="TO_SEND")
        ctx.db.add(message)
        rows.append((member, message))
    ctx.db.flush()
    recipients = [{"id": m.id, "name": member.full_name, "url": _chat_url(m.to_number, m.body)}
                  for member, m in rows]
    audit(ctx.db, ctx.business_id, ctx.user.id, "CUSTOM_MESSAGE", "whatsapp_message", recipients=len(rows))
    ctx.db.commit()
    return {"recipients": recipients}


@router.post("/broadcast", status_code=202)
def broadcast(body: BroadcastIn, ctx: Ctx = Depends(owner)):
    """Promotion to members who separately agreed to offers."""
    send_limit.check(str(ctx.business_id))
    template = _template(ctx, "PROMOTION")
    digest = hashlib.sha256(body.offer.strip().encode()).hexdigest()[:16]
    queued = 0
    for member in ctx.db.scalars(select(Member).where(
            Member.business_id == ctx.business_id, Member.is_active,
            Member.whatsapp_opt_in, Member.marketing_opt_in)).all():
        key = f"promo:{digest}:{member.id}"
        if ctx.db.scalar(select(WhatsAppMessage.id).where(
                WhatsAppMessage.business_id == ctx.business_id, WhatsAppMessage.dedupe_key == key)):
            continue
        ctx.db.add(build_message(ctx.business, template, member, member.whatsapp_number,
                                 offer=body.offer.strip(), dedupe_key=key))
        queued += 1
    audit(ctx.db, ctx.business_id, ctx.user.id, "BROADCAST", "whatsapp_message", queued=queued)
    ctx.db.commit()
    return {"queued": queued}


@router.post("/test", status_code=202)
def test_send(body: TestSendIn, ctx: Ctx = Depends(owner)):
    send_limit.check(str(ctx.business_id))
    _require_connected(ctx)
    to = normalize_phone(body.phone, ctx.business.country_code)
    message = build_message(ctx.business, _template(ctx, body.template_key), None, to)
    ctx.db.add(message)
    audit(ctx.db, ctx.business_id, ctx.user.id, "TEST_SEND", "whatsapp_message")
    ctx.db.commit()
    return {"id": message.id, "status": message.status}


@router.post("/messages/{message_id}/resend", status_code=202)
def resend(message_id: uuid.UUID, ctx: Ctx = Depends(staff)):
    send_limit.check(str(ctx.business_id))
    message = get_owned(ctx, WhatsAppMessage, message_id, "Message", lock=True)
    if message.status not in ("FAILED", "SIMULATED"):
        raise HTTPException(409, "Only failed messages can be resent")
    _require_connected(ctx)
    message.status, message.attempts, message.error = "QUEUED", 0, None
    message.next_attempt_at = utcnow()
    audit(ctx.db, ctx.business_id, ctx.user.id, "RESEND", "whatsapp_message", message.id)
    ctx.db.commit()
    return {"id": message.id, "status": message.status}


@router.post("/run-now")
def run_now(ctx: Ctx = Depends(owner)):
    """Queue today's reminders now (the worker sends them). Already-queued ones are not repeated."""
    send_limit.check(str(ctx.business_id))
    business = ctx.business
    queued = queue_for_business(ctx.db, business, ctx.today())
    return {"queued": queued}


# ---- Meta webhook (public; authenticated by signature) ---------------------

def _webhook_config(db: Session, business_id: uuid.UUID) -> WhatsAppSettings:
    set_tenant(db, business_id)
    row = db.scalar(select(WhatsAppSettings).where(WhatsAppSettings.business_id == business_id))
    if not row:
        raise HTTPException(404, "Unknown webhook")
    return row


@router.get("/webhook/{business_id}")
def verify_webhook(business_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    row = _webhook_config(db, business_id)
    params = request.query_params
    supplied = params.get("hub.verify_token", "")
    if (params.get("hub.mode") == "subscribe" and row.verify_token
            and hmac.compare_digest(supplied.encode(), row.verify_token.encode())):
        return Response(params.get("hub.challenge", ""), media_type="text/plain")
    raise HTTPException(403, "Verification failed")


RANK = {"QUEUED": 0, "SENDING": 1, "SENT": 2, "DELIVERED": 3, "READ": 4}
STOP_WORDS = {"stop", "unsubscribe", "stop all", "opt out"}


def _handle(db: Session, business_id: uuid.UUID, payload: dict) -> None:
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for status in value.get("statuses", []):
                message = db.scalar(select(WhatsAppMessage).where(
                    WhatsAppMessage.business_id == business_id,
                    WhatsAppMessage.provider_message_id == status.get("id")))
                if not message:
                    continue
                new = str(status.get("status", "")).upper()
                if new == "FAILED" and message.status != "FAILED":
                    errors = status.get("errors") or [{}]
                    message.status = "FAILED"
                    message.error = str(errors[0].get("title", "Delivery failed"))[:500]
                    db.add(Notification(business_id=business_id, kind="WHATSAPP_FAILED",
                                        member_id=message.member_id, title="WhatsApp delivery failed",
                                        body=message.error))
                elif new in RANK and RANK[new] > RANK.get(message.status, 99):
                    message.status = new  # webhooks can arrive out of order
            for incoming in value.get("messages", []):
                text = str((incoming.get("text") or {}).get("body", "")).strip().lower()
                if text not in STOP_WORDS:
                    continue
                number = "+" + str(incoming.get("from", "")).lstrip("+")
                for member in db.scalars(select(Member).where(
                        Member.business_id == business_id, Member.whatsapp_number == number)):
                    member.whatsapp_opt_in = member.marketing_opt_in = False
                    member.whatsapp_opt_out_at = utcnow()
                    audit(db, business_id, None, "OPT_OUT", "member", member.id, via="whatsapp reply")


def _process_webhook(db: Session, business_id: uuid.UUID, raw: bytes, signature: str) -> dict:
    row = _webhook_config(db, business_id)
    secret = decrypt(row.app_secret_enc)
    expected = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    if not secret or not hmac.compare_digest(expected.encode(), signature.encode()):
        raise HTTPException(401, "Bad signature")
    try:
        payload = json.loads(raw)
        db.add(WhatsAppWebhookEvent(business_id=business_id, payload=payload,
                                    payload_hash=hashlib.sha256(raw).hexdigest()))
        db.flush()
    except ValueError:
        raise HTTPException(400, "Invalid JSON")
    except IntegrityError:
        db.rollback()
        return {"duplicate": True}
    _handle(db, business_id, payload)
    db.commit()
    return {"ok": True}


@router.post("/webhook/{business_id}")
async def receive_webhook(business_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    raw = await request.body()
    if len(raw) > 1_000_000:
        raise HTTPException(413, "Payload too large")
    return await run_in_threadpool(_process_webhook, db, business_id, raw,
                                   request.headers.get("x-hub-signature-256", ""))
