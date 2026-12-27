import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, EmailStr, Field, StringConstraints

Text120 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Amount = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]
PositiveAmount = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]
Password = Annotated[str, Field(min_length=10, max_length=128)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginIn(Body):
    email: EmailStr
    password: str = Field(max_length=128)


class ChangePasswordIn(Body):
    current_password: str = Field(max_length=128)
    new_password: Password


class MemberIn(Body):
    full_name: Text120
    phone: str = Field(max_length=25)
    whatsapp_number: str | None = Field(None, max_length=25)
    email: EmailStr | None = None
    date_of_birth: date | None = None
    gender: str | None = Field(None, max_length=30)
    address: str = Field("", max_length=500)
    emergency_contact: str = Field("", max_length=200)
    admin_notes: str = Field("", max_length=4000)
    medical_notes: str | None = Field(None, max_length=4000)
    medical_consent: bool = False
    whatsapp_opt_in: bool = False
    marketing_opt_in: bool = False


class PlanIn(Body):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    description: str = Field("", max_length=1000)
    access_privileges: str = Field("", max_length=1000)
    duration_value: int = Field(gt=0, le=3650)
    duration_unit: Literal["MONTH", "DAY"] = "MONTH"
    price: Amount
    joining_fee: Amount = Decimal(0)
    discount: Amount = Decimal(0)
    tax_percent: Decimal = Field(Decimal(0), ge=0, le=100, decimal_places=2)
    is_active: bool = True


class SubscriptionIn(Body):
    member_id: uuid.UUID
    plan_id: uuid.UUID | None = None
    custom_days: int | None = Field(None, gt=0, le=3650)
    custom_price: Amount | None = None
    start_date: date | None = None  # owner only
    extra_discount: Amount = Decimal(0)
    include_joining_fee: bool | None = None  # default: only for a first subscription
    idempotency_key: str = Field(min_length=8, max_length=80)


class ReasonIn(Body):
    reason: str = Field(min_length=3, max_length=500)


class ExtendIn(ReasonIn):
    days: int = Field(gt=0, le=365)


class DatesIn(ReasonIn):
    start_date: date
    expiry_date: date


class PaymentIn(Body):
    subscription_id: uuid.UUID
    amount: PositiveAmount
    method: Literal["CASH", "UPI", "BANK_TRANSFER", "CARD"]
    transaction_reference: str | None = Field(None, max_length=100)
    funds_confirmed: bool = False  # staff checked the money actually arrived
    notes: str = Field("", max_length=1000)
    idempotency_key: str = Field(min_length=8, max_length=80)


class RefundIn(ReasonIn):
    amount: PositiveAmount


class WhatsAppSettingsIn(Body):
    phone_number_id: str = Field("", max_length=40, pattern=r"^\d*$")
    waba_id: str = Field("", max_length=40, pattern=r"^\d*$")
    api_version: str = Field("v23.0", pattern=r"^v\d{1,2}\.\d$")
    access_token: str | None = Field(None, max_length=1000)  # None keeps the stored one
    app_secret: str | None = Field(None, max_length=200)
    verify_token: str = Field("", max_length=80)
    is_enabled: bool = False


class TemplateIn(Body):
    meta_name: str = Field(pattern=r"^[a-z0-9_]{1,120}$")
    language: str = Field("en", pattern=r"^[a-z]{2}(_[A-Z]{2})?$")
    body: str = Field(min_length=1, max_length=1024)
    variables: list[Literal["member_name", "expiry_date", "gym_name", "amount", "plan_name", "offer", "start_date", "end_date", "duration"]]


class ScheduleIn(Body):
    days_before: int = Field(ge=-90, le=90)
    template_id: uuid.UUID
    is_enabled: bool = True


class SendIn(Body):
    member_id: uuid.UUID
    template_key: str = Field(max_length=40)


class TestSendIn(Body):
    phone: str = Field(max_length=25)
    template_key: str = Field(max_length=40)


class GymSettingsIn(Body):
    name: Text120
    timezone: str = Field(max_length=50)
    address: str = Field("", max_length=500)
    contact_phone: str = Field("", max_length=20)
    expiring_soon_days: int = Field(7, ge=1, le=60)
    reminder_hour: int = Field(10, ge=0, le=23)
    inactive_after_days: int = Field(15, ge=1, le=365)
    instagram_url: str = Field("", max_length=200, pattern=r"^(https://(www\.)?instagram\.com/[A-Za-z0-9._/?=&%-]+)?$")


class StaffIn(Body):
    email: EmailStr
    full_name: Text120
    role: Literal["OWNER", "RECEPTIONIST"]
    password: Password | None = None  # local auth mode
    supabase_user_id: uuid.UUID | None = None  # supabase auth mode


class GymIn(Body):
    name: Text120
    slug: str = Field(pattern=r"^[a-z0-9-]{2,60}$")
    member_prefix: str = Field("GY", pattern=r"^[A-Z]{1,6}$")
    saas_plan: Literal["STARTER", "PROFESSIONAL", "ENTERPRISE"] = "STARTER"
    owner_email: EmailStr
    owner_name: Text120
    owner_password: Password | None = None
    owner_supabase_user_id: uuid.UUID | None = None


class SetupIn(Body):
    gym_name: Text120
    full_name: Text120
    email: EmailStr
    password: Password


class LoginCreateIn(Body):
    email: EmailStr
    password: Password | None = None
    supabase_user_id: uuid.UUID | None = None


class TrainerIn(Body):
    name: Text120
    phone: str = Field("", max_length=20)
    email: str = Field("", max_length=200)
    specialisation: str = Field("", max_length=200)
    joining_date: date | None = None
    availability: str = Field("", max_length=1000)
    compensation: Amount | None = None


class AssignIn(Body):
    member_id: uuid.UUID


class SessionIn(Body):
    trainer_id: uuid.UUID
    member_id: uuid.UUID
    starts_at: AwareDatetime
    duration_minutes: int = Field(60, ge=15, le=480)
    notes: str = Field("", max_length=500)


class SessionStatusIn(Body):
    status: Literal["SCHEDULED", "COMPLETED", "CANCELLED"]


class ExerciseIn(Body):
    day: int = Field(ge=1, le=7)
    name: Text120
    sets: int | None = Field(None, ge=1, le=100)
    reps: int | None = Field(None, ge=1, le=1000)
    duration_seconds: int | None = Field(None, ge=1, le=36000)
    rest_seconds: int | None = Field(None, ge=0, le=3600)
    notes: str = Field("", max_length=300)


class WorkoutIn(Body):
    name: Text120
    start_date: date | None = None
    end_date: date | None = None
    notes: str = Field("", max_length=1000)
    exercises: list[ExerciseIn] = Field(min_length=1, max_length=100)


class QrIn(Body):
    code: str = Field(max_length=100)


class CustomMessageIn(Body):
    text: str = Field(min_length=1, max_length=900)
    audience: Literal["ANNOUNCEMENT", "OFFER"] = "ANNOUNCEMENT"


class BroadcastIn(Body):
    offer: str = Field(min_length=5, max_length=500)


class ChangePlanIn(ReasonIn):
    plan_id: uuid.UUID
    credit: Amount | None = None
    idempotency_key: str = Field(min_length=8, max_length=80)


class ConsentIn(Body):
    whatsapp_opt_in: bool
    marketing_opt_in: bool


class ChatTurn(Body):
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=8000)


class AskIn(Body):
    question: str = Field(min_length=2, max_length=1000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)
