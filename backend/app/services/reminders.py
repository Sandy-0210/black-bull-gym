"""Daily renewal reminders. Safe to run any number of times a day."""
import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import set_tenant
from ..models import (
    Business, BusinessSettings, Member, ReminderLog, ReminderSchedule, Subscription, WhatsAppTemplate,
)
from .whatsapp import build_message

log = logging.getLogger("reminders")


def queue_for_business(db: Session, business: Business, today: date) -> int:
    set_tenant(db, business.id)
    queued = 0
    schedules = db.execute(select(ReminderSchedule, WhatsAppTemplate)
                           .join(WhatsAppTemplate, WhatsAppTemplate.id == ReminderSchedule.template_id)
                           .where(ReminderSchedule.business_id == business.id,
                                  ReminderSchedule.is_enabled)).all()
    for schedule, template in schedules:
        target = today + timedelta(days=schedule.days_before)
        rows = db.execute(select(Subscription, Member).join(Member, Member.id == Subscription.member_id).where(
            Subscription.business_id == business.id, Subscription.status == "ACTIVE",
            Subscription.expiry_date == target,
            Member.is_active, Member.whatsapp_opt_in)).all()
        for sub, member in rows:
            renewed = db.scalar(select(Subscription.id).where(
                Subscription.member_id == member.id, Subscription.id != sub.id,
                Subscription.status.in_(("ACTIVE", "FROZEN")), Subscription.expiry_date > target).limit(1))
            if renewed:
                continue
            already = db.scalar(select(ReminderLog.id).where(
                ReminderLog.subscription_id == sub.id, ReminderLog.days_before == schedule.days_before,
                ReminderLog.scheduled_date == today))
            if already:
                continue
            try:
                with db.begin_nested():  # the unique constraint settles races between workers
                    message = build_message(business, template, member, member.whatsapp_number, sub,
                                            dedupe_key=f"reminder:{sub.id}:{schedule.days_before}:{today}")
                    db.add(message)
                    db.flush()
                    db.add(ReminderLog(business_id=business.id, subscription_id=sub.id, member_id=member.id,
                                       days_before=schedule.days_before, scheduled_date=today,
                                       message_id=message.id))
                queued += 1
            except IntegrityError:
                log.info("Reminder already queued for subscription %s", sub.id)
    db.commit()
    return queued


def run_due_reminders(db: Session, now: datetime | None = None) -> int:
    """Queue today's reminders for every gym whose local send hour has arrived."""
    set_tenant(db, bypass=True)
    gyms = db.execute(select(Business, BusinessSettings.reminder_hour)
                      .outerjoin(BusinessSettings, BusinessSettings.business_id == Business.id)
                      .where(Business.is_active)).all()
    total = 0
    for business, hour in gyms:
        local = (now or datetime.now(ZoneInfo("UTC"))).astimezone(ZoneInfo(business.timezone))
        if local.hour < (10 if hour is None else hour):
            continue
        try:
            total += queue_for_business(db, business, local.date())
        except Exception:
            db.rollback()
            log.exception("Reminder run failed for business %s", business.id)
    return total
