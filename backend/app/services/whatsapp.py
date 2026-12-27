"""WhatsApp Cloud API: queueing, sending, retries and default templates."""
import logging
from datetime import timedelta

import httpx
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import set_tenant
from ..models import (
    Business, Member, Notification, ReminderSchedule, Subscription, WhatsAppMessage,
    WhatsAppSettings, WhatsAppTemplate, utcnow,
)
from ..security import decrypt

log = logging.getLogger("whatsapp")
MAX_ATTEMPTS = 4

V = ["member_name", "gym_name", "expiry_date"]
DEFAULT_TEMPLATES = {
    "REMINDER_7_DAYS": ("renewal_reminder_7_days", V,
        "Hi {{1}} 👋\n\nYour {{2}} Gym membership is expiring on {{3}}.\n\nWe would love to have you continue your fitness journey with us!\n\nPlease contact us for renewal details.\n\nStay strong! 💪"),
    "REMINDER_3_DAYS": ("renewal_reminder_3_days", V,
        "Hi {{1}}!\n\nJust a reminder that your {{2}} Gym membership expires in 3 days, on {{3}}.\n\nRenew your membership to continue your workouts without interruption."),
    "REMINDER_1_DAY": ("renewal_reminder_1_day", V,
        "Hi {{1}},\n\nYour {{2}} membership expires tomorrow ({{3}}).\n\nPlease renew your subscription to continue your fitness journey."),
    "REMINDER_EXPIRY_DAY": ("renewal_reminder_today", V,
        "Hi {{1}},\n\nYour {{2}} Gym membership expires today ({{3}}).\n\nYou can renew to continue training with us."),
    "REMINDER_EXPIRED": ("membership_expired", V,
        "Hi {{1}},\n\nYour {{2}} Gym membership expired on {{3}}.\n\nWe would be happy to welcome you back!"),
    "PAYMENT_CONFIRMATION": ("payment_confirmation", ["member_name", "amount", "gym_name"],
        "Hi {{1}}, we have received your payment of {{2}} at {{3}}. Thank you!"),
    "MEMBERSHIP_ACTIVATED": ("membership_activated", ["member_name", "plan_name", "gym_name", "expiry_date"],
        "Hi {{1}}, your {{2}} membership at {{3}} is active until {{4}}."),
}
DEFAULT_TEMPLATES["PROMOTION"] = (
    "promotion_offer", ["member_name", "gym_name", "offer"],
    "Hi {{1}}, an offer from {{2}}: {{3}}\n\nReply STOP to stop receiving messages.")
DEFAULT_SCHEDULE = {7: "REMINDER_7_DAYS", 3: "REMINDER_3_DAYS", 1: "REMINDER_1_DAY",
                    0: "REMINDER_EXPIRY_DAY", -3: "REMINDER_EXPIRED"}


def install_defaults(db: Session, business_id) -> None:
    by_key = {}
    for key, (name, variables, body) in DEFAULT_TEMPLATES.items():
        by_key[key] = WhatsAppTemplate(business_id=business_id, key=key, meta_name=name,
                                       body=body, variables=list(variables))
        db.add(by_key[key])
    db.flush()
    for days, key in DEFAULT_SCHEDULE.items():
        db.add(ReminderSchedule(business_id=business_id, days_before=days, template_id=by_key[key].id))


def _short(day) -> str:
    return f"{day.day}-{day:%b-%Y}"  # 7-Aug-2026


def _duration(sub) -> str:
    """"4 Months" or "15 Days", from the membership's own dates."""
    if not (sub and sub.start_date and sub.expiry_date):
        return "-"
    days = (sub.expiry_date - sub.start_date).days + 1
    count, unit = (round(days / 30.44), "Month") if days >= 28 else (days, "Day")
    return f"{count} {unit}{'' if count == 1 else 's'}"


def build_message(business: Business, template: WhatsAppTemplate, member: Member | None, to: str,
                  sub: Subscription | None = None, amount=None, dedupe_key=None,
                  offer: str = "") -> WhatsAppMessage:
    values = {
        "member_name": member.full_name if member else "Test Member",
        "gym_name": business.name,
        "expiry_date": sub.expiry_date.strftime("%d %b %Y") if sub and sub.expiry_date else "-",
        "plan_name": sub.plan_name if sub else "-",
        "start_date": _short(sub.start_date) if sub and sub.start_date else "-",
        "end_date": _short(sub.expiry_date) if sub and sub.expiry_date else "-",
        "duration": _duration(sub),
        "amount": f"{business.currency} {amount}" if amount is not None else "-",
        "offer": offer or "-",
    }
    params = [values[name] for name in template.variables]
    body = template.body
    for i, value in enumerate(params, 1):
        body = body.replace("{{%d}}" % i, value)
    return WhatsAppMessage(
        business_id=business.id, member_id=member.id if member else None,
        subscription_id=sub.id if sub else None, template_key=template.key,
        template_name=template.meta_name, language=template.language, to_number=to,
        params=params, body=body, dedupe_key=dedupe_key)


def notify_member(db: Session, business: Business, member: Member, key: str, sub=None, amount=None,
                  dedupe_key: str | None = None) -> WhatsAppMessage | None:
    """Queue a transactional message, only for members who opted in."""
    if not member.whatsapp_opt_in:
        return None
    template = db.scalar(select(WhatsAppTemplate).where(
        WhatsAppTemplate.business_id == business.id, WhatsAppTemplate.key == key))
    if not template:
        return None
    message = build_message(business, template, member, member.whatsapp_number, sub, amount, dedupe_key)
    db.add(message)
    return message


class SendError(Exception):
    def __init__(self, message: str, retryable: bool):
        super().__init__(message)
        self.retryable = retryable


def call_cloud_api(config: WhatsAppSettings, message: WhatsAppMessage, client: httpx.Client) -> str:
    components = []
    if message.params:
        components = [{"type": "body", "parameters": [{"type": "text", "text": p} for p in message.params]}]
    try:
        response = client.post(
            f"https://graph.facebook.com/{config.api_version}/{config.phone_number_id}/messages",
            headers={"Authorization": f"Bearer {decrypt(config.access_token_enc)}"},
            json={"messaging_product": "whatsapp", "to": message.to_number.lstrip("+"), "type": "template",
                  "template": {"name": message.template_name, "language": {"code": message.language},
                               "components": components}},
            timeout=20,
        )
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise SendError(f"Could not reach WhatsApp: {type(exc).__name__}", retryable=True)
    except httpx.HTTPError as exc:
        # The request may have been accepted. Retrying could message the member twice.
        raise SendError(f"Outcome unknown ({type(exc).__name__}); check before resending", retryable=False)
    if response.status_code == 429:
        raise SendError("Rate limited by WhatsApp", retryable=True)
    try:
        data = response.json()
        if response.is_success:
            return data["messages"][0]["id"]
        detail = data["error"]["message"]
    except (ValueError, KeyError, IndexError, TypeError):
        detail = f"Unexpected response (HTTP {response.status_code})"
    raise SendError(str(detail)[:500], retryable=False)


def _fail(db: Session, message: WhatsAppMessage, error: str) -> None:
    message.status = "FAILED"
    message.error = error
    db.add(Notification(business_id=message.business_id, kind="WHATSAPP_FAILED", member_id=message.member_id,
                        title="WhatsApp message failed", body=f"{message.template_key}: {error}"))


def deliver(db: Session, message: WhatsAppMessage, client: httpx.Client) -> None:
    """Send one message that has already been claimed (status SENDING)."""
    member = db.get(Member, message.member_id) if message.member_id else None
    if member and not member.whatsapp_opt_in:
        message.status, message.error = "SKIPPED", "Member opted out"
        return
    if member and message.template_key == "PROMOTION" and not member.marketing_opt_in:
        message.status, message.error = "SKIPPED", "No consent for promotions"
        return
    if get_settings().whatsapp_dry_run:
        message.status, message.error = "SIMULATED", "Dry run: nothing was sent"
        return
    config = db.scalar(select(WhatsAppSettings).where(WhatsAppSettings.business_id == message.business_id))
    if not (config and config.is_enabled and config.phone_number_id and decrypt(config.access_token_enc)):
        # No automatic connection: hold it for staff to send from their own WhatsApp.
        message.status, message.error = "TO_SEND", None
        return
    message.attempts += 1
    try:
        message.provider_message_id = call_cloud_api(config, message, client)
        message.status, message.sent_at, message.error = "SENT", utcnow(), None
    except SendError as exc:
        if exc.retryable and message.attempts < MAX_ATTEMPTS:
            message.status, message.error = "QUEUED", str(exc)
            message.next_attempt_at = utcnow() + timedelta(minutes=5 ** message.attempts)
        else:
            _fail(db, message, str(exc))


def process_queue(db: Session, limit: int = 100, client: httpx.Client | None = None) -> int:
    set_tenant(db, bypass=True)
    # A worker that died mid-send leaves SENDING rows. Surface them instead of resending.
    for stuck in db.scalars(select(WhatsAppMessage).where(
            WhatsAppMessage.status == "SENDING",
            WhatsAppMessage.updated_at < utcnow() - timedelta(minutes=10))):
        _fail(db, stuck, "Outcome unknown (sender stopped); check before resending")
    db.commit()
    due = db.scalars(select(WhatsAppMessage.id).where(
        WhatsAppMessage.status == "QUEUED", WhatsAppMessage.next_attempt_at <= utcnow()
    ).order_by(WhatsAppMessage.next_attempt_at).limit(limit)).all()
    done = 0
    own_client = client or httpx.Client()
    try:
        for message_id in due:
            claimed = db.execute(update(WhatsAppMessage).where(
                WhatsAppMessage.id == message_id, WhatsAppMessage.status == "QUEUED"
            ).values(status="SENDING", updated_at=utcnow()).execution_options(synchronize_session=False))
            db.commit()
            if claimed.rowcount != 1:
                continue  # another worker has it
            message = db.get(WhatsAppMessage, message_id, populate_existing=True)
            try:
                deliver(db, message, own_client)
                db.commit()
                done += 1
            except Exception:
                db.rollback()
                log.exception("Failed to process message %s", message_id)
    finally:
        if client is None:
            own_client.close()
    return done
