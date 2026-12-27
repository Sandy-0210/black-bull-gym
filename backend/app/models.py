import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint,
    Index, Integer, Numeric, String, Text, UniqueConstraint, Uuid, text,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


Money = Numeric(12, 2)
TZ = DateTime(timezone=True)


class Row:
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(TZ, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(TZ, default=utcnow, onupdate=utcnow)


class Tenant(Row):
    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id"), index=True)


def same_business(column: str, table: str) -> ForeignKeyConstraint:
    """Composite key: a row can only reference a parent belonging to the same gym."""
    return ForeignKeyConstraint(["business_id", column], [f"{table}.business_id", f"{table}.id"])


def tenant_key(table: str) -> UniqueConstraint:
    return UniqueConstraint("business_id", "id", name=f"uq_{table}_tenant")


class Business(Row, Base):
    __tablename__ = "businesses"
    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    member_prefix: Mapped[str] = mapped_column(String(6), default="BB")
    member_seq: Mapped[int] = mapped_column(Integer, default=0)
    receipt_seq: Mapped[int] = mapped_column(Integer, default=0)
    timezone: Mapped[str] = mapped_column(String(50), default="Asia/Kolkata")
    country_code: Mapped[str] = mapped_column(String(2), default="IN")
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    saas_plan: Mapped[str] = mapped_column(String(20), default="STARTER")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class BusinessSettings(Tenant, Base):
    __tablename__ = "business_settings"
    __table_args__ = (UniqueConstraint("business_id"),)
    address: Mapped[str] = mapped_column(Text, default="")
    contact_phone: Mapped[str] = mapped_column(String(20), default="")
    expiring_soon_days: Mapped[int] = mapped_column(Integer, default=7)
    reminder_hour: Mapped[int] = mapped_column(Integer, default=10)
    inactive_after_days: Mapped[int] = mapped_column(Integer, default=15)
    instagram_url: Mapped[str] = mapped_column(String(200), default="")


class User(Row, Base):
    __tablename__ = "users"
    business_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("businesses.id"), index=True)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    full_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str | None] = mapped_column(String(300))  # local auth mode only
    auth_provider_id: Mapped[str | None] = mapped_column(String(60), unique=True)  # Supabase user id
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    token_version: Mapped[int] = mapped_column(Integer, default=0)


class UserRole(Row, Base):
    __tablename__ = "user_roles"
    __table_args__ = (
        UniqueConstraint("user_id", "role"),
        CheckConstraint("role in ('SUPER_ADMIN','OWNER','RECEPTIONIST','TRAINER','MEMBER')"),
    )
    business_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("businesses.id"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(String(20))


class Trainer(Tenant, Base):
    __tablename__ = "trainers"
    __table_args__ = (tenant_key("trainers"),)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(20), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    specialisation: Mapped[str] = mapped_column(String(200), default="")
    joining_date: Mapped[date | None] = mapped_column(Date)
    availability: Mapped[str] = mapped_column(Text, default="")
    compensation: Mapped[Decimal | None] = mapped_column(Money)
    deleted_at: Mapped[datetime | None] = mapped_column(TZ)


class Member(Tenant, Base):
    __tablename__ = "members"
    __table_args__ = (
        tenant_key("members"),
        UniqueConstraint("business_id", "member_code"),
        UniqueConstraint("business_id", "phone"),
    )
    member_code: Mapped[str] = mapped_column(String(20))
    full_name: Mapped[str] = mapped_column(String(120), index=True)
    photo_path: Mapped[str | None] = mapped_column(String(300))
    phone: Mapped[str] = mapped_column(String(20))
    whatsapp_number: Mapped[str] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(200))
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    gender: Mapped[str | None] = mapped_column(String(30))
    address: Mapped[str] = mapped_column(Text, default="")
    emergency_contact: Mapped[str] = mapped_column(String(200), default="")
    registration_date: Mapped[date] = mapped_column(Date, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    admin_notes: Mapped[str] = mapped_column(Text, default="")
    medical_notes: Mapped[str] = mapped_column(Text, default="")  # owner only
    medical_consent_at: Mapped[datetime | None] = mapped_column(TZ)
    whatsapp_opt_in: Mapped[bool] = mapped_column(Boolean, default=False)
    whatsapp_opt_in_at: Mapped[datetime | None] = mapped_column(TZ)
    whatsapp_opt_out_at: Mapped[datetime | None] = mapped_column(TZ)
    marketing_opt_in: Mapped[bool] = mapped_column(Boolean, default=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), unique=True)  # portal login


class TrainerAssignment(Tenant, Base):
    __tablename__ = "trainer_assignments"
    __table_args__ = (
        same_business("trainer_id", "trainers"), same_business("member_id", "members"),
        UniqueConstraint("trainer_id", "member_id"),
    )
    trainer_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid)


class MembershipPlan(Tenant, Base):
    __tablename__ = "membership_plans"
    __table_args__ = (
        tenant_key("membership_plans"),
        CheckConstraint("duration_value > 0"), CheckConstraint("price >= 0"),
    )
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(Text, default="")
    access_privileges: Mapped[str] = mapped_column(Text, default="")
    duration_value: Mapped[int] = mapped_column(Integer)
    duration_unit: Mapped[str] = mapped_column(String(6), default="MONTH")  # MONTH | DAY
    price: Mapped[Decimal] = mapped_column(Money)
    joining_fee: Mapped[Decimal] = mapped_column(Money, default=0)
    discount: Mapped[Decimal] = mapped_column(Money, default=0)
    tax_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Subscription(Tenant, Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        tenant_key("subscriptions"),
        same_business("member_id", "members"), same_business("plan_id", "membership_plans"),
        CheckConstraint("status in ('PENDING_PAYMENT','ACTIVE','FROZEN','CANCELLED')"),
        CheckConstraint("final_amount >= 0"),
        UniqueConstraint("business_id", "idempotency_key"),
        # one unpaid renewal per member at a time, so a double click cannot create two
        Index("uq_one_pending_per_member", "member_id", unique=True,
              postgresql_where=text("status = 'PENDING_PAYMENT'"),
              sqlite_where=text("status = 'PENDING_PAYMENT'")),
    )
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    plan_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)  # null = custom duration
    plan_name: Mapped[str] = mapped_column(String(80))
    duration_value: Mapped[int] = mapped_column(Integer)
    duration_unit: Mapped[str] = mapped_column(String(6))
    start_date: Mapped[date | None] = mapped_column(Date)  # set at activation
    expiry_date: Mapped[date | None] = mapped_column(Date, index=True)  # last valid day
    requested_start_date: Mapped[date | None] = mapped_column(Date)
    original_price: Mapped[Decimal] = mapped_column(Money)
    joining_fee: Mapped[Decimal] = mapped_column(Money, default=0)
    discount: Mapped[Decimal] = mapped_column(Money, default=0)
    tax_amount: Mapped[Decimal] = mapped_column(Money, default=0)
    final_amount: Mapped[Decimal] = mapped_column(Money)
    status: Mapped[str] = mapped_column(String(20), default="PENDING_PAYMENT", index=True)
    frozen_on: Mapped[date | None] = mapped_column(Date)
    activated_at: Mapped[datetime | None] = mapped_column(TZ)
    is_renewal: Mapped[bool] = mapped_column(Boolean, default=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    replaces_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)  # plan change: cancelled on activation
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class SubscriptionHistory(Tenant, Base):
    __tablename__ = "subscription_history"
    __table_args__ = (same_business("subscription_id", "subscriptions"),)
    subscription_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    action: Mapped[str] = mapped_column(String(30))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    performed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class Payment(Tenant, Base):
    __tablename__ = "payments"
    __table_args__ = (
        tenant_key("payments"),
        same_business("member_id", "members"), same_business("subscription_id", "subscriptions"),
        CheckConstraint("amount > 0"),
        CheckConstraint("method in ('CASH','UPI','BANK_TRANSFER','CARD')"),
        CheckConstraint("status in ('PENDING','VERIFIED','REJECTED')"),
        UniqueConstraint("business_id", "idempotency_key"),
        UniqueConstraint("business_id", "receipt_number"),
        UniqueConstraint("business_id", "method", "transaction_reference"),
    )
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    subscription_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    receipt_number: Mapped[str | None] = mapped_column(String(30))  # issued on verification
    amount: Mapped[Decimal] = mapped_column(Money)
    payment_date: Mapped[date] = mapped_column(Date, index=True)
    method: Mapped[str] = mapped_column(String(20))
    transaction_reference: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(10), index=True)
    received_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    verified_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    notes: Mapped[str] = mapped_column(Text, default="")
    idempotency_key: Mapped[str] = mapped_column(String(80))


class PaymentAdjustment(Tenant, Base):
    __tablename__ = "payment_adjustments"
    __table_args__ = (same_business("payment_id", "payments"), CheckConstraint("amount > 0"))
    payment_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    kind: Mapped[str] = mapped_column(String(10), default="REFUND")
    amount: Mapped[Decimal] = mapped_column(Money)
    reason: Mapped[str] = mapped_column(Text)
    adjustment_date: Mapped[date] = mapped_column(Date, index=True)
    performed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))


class WhatsAppSettings(Tenant, Base):
    __tablename__ = "whatsapp_settings"
    __table_args__ = (UniqueConstraint("business_id"),)
    phone_number_id: Mapped[str] = mapped_column(String(40), default="")
    waba_id: Mapped[str] = mapped_column(String(40), default="")
    api_version: Mapped[str] = mapped_column(String(10), default="v23.0")
    access_token_enc: Mapped[str] = mapped_column(Text, default="")
    app_secret_enc: Mapped[str] = mapped_column(Text, default="")
    verify_token: Mapped[str] = mapped_column(String(80), default="")
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=False)


class WhatsAppTemplate(Tenant, Base):
    __tablename__ = "whatsapp_templates"
    __table_args__ = (tenant_key("whatsapp_templates"), UniqueConstraint("business_id", "key"))
    key: Mapped[str] = mapped_column(String(40))  # internal purpose, e.g. REMINDER_7_DAYS
    meta_name: Mapped[str] = mapped_column(String(120))  # name approved in Meta
    language: Mapped[str] = mapped_column(String(10), default="en")
    body: Mapped[str] = mapped_column(Text)  # preview; {{1}}.. match the approved template
    variables: Mapped[list] = mapped_column(JSON, default=list)


class ReminderSchedule(Tenant, Base):
    __tablename__ = "reminder_schedules"
    __table_args__ = (
        tenant_key("reminder_schedules"), same_business("template_id", "whatsapp_templates"),
        UniqueConstraint("business_id", "days_before"),
    )
    days_before: Mapped[int] = mapped_column(Integer)  # negative = after expiry
    template_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class WhatsAppMessage(Tenant, Base):
    __tablename__ = "whatsapp_messages"
    __table_args__ = (
        tenant_key("whatsapp_messages"), same_business("member_id", "members"),
        UniqueConstraint("business_id", "dedupe_key"),
        Index("ix_wa_queue", "status", "next_attempt_at"),
    )
    member_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    template_key: Mapped[str] = mapped_column(String(40))
    template_name: Mapped[str] = mapped_column(String(120))
    language: Mapped[str] = mapped_column(String(10))
    to_number: Mapped[str] = mapped_column(String(20))
    params: Mapped[list] = mapped_column(JSON, default=list)
    body: Mapped[str] = mapped_column(Text)
    # QUEUED SENDING SENT DELIVERED READ FAILED SKIPPED SIMULATED TO_SEND MANUAL
    status: Mapped[str] = mapped_column(String(12), default="QUEUED", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(TZ, default=utcnow)
    provider_message_id: Mapped[str | None] = mapped_column(String(200), index=True)
    error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(TZ)
    dedupe_key: Mapped[str | None] = mapped_column(String(160))


class WhatsAppWebhookEvent(Tenant, Base):
    __tablename__ = "whatsapp_webhook_events"
    __table_args__ = (UniqueConstraint("business_id", "payload_hash"),)
    payload_hash: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON)


class ReminderLog(Tenant, Base):
    __tablename__ = "reminder_logs"
    __table_args__ = (
        same_business("subscription_id", "subscriptions"), same_business("message_id", "whatsapp_messages"),
        UniqueConstraint("subscription_id", "days_before", "scheduled_date", name="uq_reminder_once"),
    )
    subscription_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    days_before: Mapped[int] = mapped_column(Integer)
    scheduled_date: Mapped[date] = mapped_column(Date)
    message_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)


class Attendance(Tenant, Base):
    __tablename__ = "attendance"
    __table_args__ = (
        same_business("member_id", "members"),
        Index("uq_one_open_visit", "member_id", unique=True,
              postgresql_where=text("check_out_at is null"), sqlite_where=text("check_out_at is null")),
    )
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    visit_date: Mapped[date] = mapped_column(Date, index=True)
    check_in_at: Mapped[datetime] = mapped_column(TZ, default=utcnow)
    check_out_at: Mapped[datetime | None] = mapped_column(TZ)
    method: Mapped[str] = mapped_column(String(10), default="MANUAL")


class WorkoutPlan(Tenant, Base):
    __tablename__ = "workout_plans"
    __table_args__ = (tenant_key("workout_plans"), same_business("member_id", "members"))
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    trainer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("trainers.id"))
    name: Mapped[str] = mapped_column(String(120))
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str] = mapped_column(Text, default="")


class WorkoutExercise(Tenant, Base):
    __tablename__ = "workout_exercises"
    __table_args__ = (tenant_key("workout_exercises"), same_business("plan_id", "workout_plans"))
    plan_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    day: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(120))
    sets: Mapped[int | None] = mapped_column(Integer)
    reps: Mapped[int | None] = mapped_column(Integer)
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    rest_seconds: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str] = mapped_column(Text, default="")


class WorkoutProgress(Tenant, Base):
    __tablename__ = "workout_progress"
    __table_args__ = (same_business("exercise_id", "workout_exercises"),)
    exercise_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    completed_on: Mapped[date] = mapped_column(Date)
    notes: Mapped[str] = mapped_column(Text, default="")


class TrainingSession(Tenant, Base):
    __tablename__ = "training_sessions"
    __table_args__ = (same_business("trainer_id", "trainers"), same_business("member_id", "members"))
    trainer_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    member_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    starts_at: Mapped[datetime] = mapped_column(TZ, index=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=60)
    status: Mapped[str] = mapped_column(String(12), default="SCHEDULED")
    notes: Mapped[str] = mapped_column(Text, default="")


class Notification(Tenant, Base):
    __tablename__ = "notifications"
    kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    member_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("members.id"))
    read_at: Mapped[datetime | None] = mapped_column(TZ)


class AuditLog(Row, Base):
    __tablename__ = "audit_logs"
    business_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("businesses.id"), index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(60))
    entity: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(40), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
