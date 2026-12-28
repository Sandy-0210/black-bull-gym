import hashlib
import hmac
import json
import uuid
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.config import Settings, get_settings
from app.db import make_engine
from app.deps import today_for
from app.models import Business, Member, Subscription, WhatsAppMessage
from app.services import whatsapp
from app.services.reminders import queue_for_business, run_due_reminders
from app.services.subscriptions import expiry_for


@pytest.mark.parametrize("start,months,expected", [
    (date(2027, 1, 1), 1, date(2027, 1, 31)),
    (date(2027, 1, 15), 3, date(2027, 4, 14)),
    (date(2027, 1, 31), 1, date(2027, 2, 28)),
    (date(2028, 2, 29), 12, date(2029, 2, 28)),
])
def test_expiry_dates(start, months, expected):
    assert expiry_for(start, months, "MONTH") == expected


def today(db, gym):
    return today_for(db.get(Business, gym.id))


def test_register_pay_activate_then_renew_extends(db, gym):
    member, plan = gym.member(), gym.plan()
    assert member["member_code"] == "BB0001"
    sub = gym.subscribe(member, plan)
    assert sub["status"] == "PENDING_PAYMENT" and sub["start_date"] is None

    gym.pay(sub, "400")
    assert gym.sub(sub)["status"] == "PENDING_PAYMENT"  # partial payment does not activate
    gym.pay(sub, "700", expect=409)  # overpayment
    gym.pay(sub, "600")
    first = gym.sub(sub)
    assert first["status"] == "ACTIVE" and first["start_date"] == str(today(db, gym))

    renewal = gym.subscribe(member, plan)
    gym.pay(renewal)
    renewed = gym.sub(renewal)
    assert date.fromisoformat(renewed["start_date"]) == date.fromisoformat(first["expiry_date"]) + timedelta(days=1)
    assert renewed["is_renewal"]


def test_lapsed_membership_restarts_today(db, gym):
    member, plan = gym.member(), gym.plan()
    old = gym.subscribe(member, plan)
    gym.pay(old)
    row = db.get(Subscription, uuid.UUID(old["id"]))
    row.start_date, row.expiry_date = today(db, gym) - timedelta(days=60), today(db, gym) - timedelta(days=30)
    db.commit()
    renewal = gym.subscribe(member, plan)
    gym.pay(renewal)
    assert gym.sub(renewal)["start_date"] == str(today(db, gym))


def test_unverified_payment_does_not_activate(gym):
    sub = gym.subscribe(gym.member(), gym.plan())
    payment = gym.pay(sub, method="UPI", transaction_reference="UTR1")
    assert payment["status"] == "PENDING" and payment["receipt_number"] is None
    assert gym.sub(sub)["status"] == "PENDING_PAYMENT"
    gym.post(f"/payments/{payment['id']}/verify")
    assert gym.sub(sub)["status"] == "ACTIVE"
    gym.post(f"/payments/{payment['id']}/verify", expect=409)


def test_duplicates_are_blocked(gym):
    member, plan = gym.member(), gym.plan()
    gym.post("/members", {"full_name": "Copy", "phone": "+91 98450 12345"}, expect=409)
    body = {"member_id": member["id"], "plan_id": plan["id"], "idempotency_key": "same-key-123"}
    first = gym.post("/subscriptions", body)
    assert gym.post("/subscriptions", body, expect=200)["id"] == first["id"]
    gym.subscribe(member, plan, expect=409)
    pay = {"subscription_id": first["id"], "amount": "500", "method": "CASH", "idempotency_key": "pay-key-123"}
    a = gym.post("/payments", pay)
    assert gym.post("/payments", pay, expect=200)["id"] == a["id"]
    assert float(gym.sub(first)["paid"]) == 500


def test_tenants_cannot_see_or_touch_each_other(gym, other_gym):
    member, plan = gym.member(), gym.plan()
    sub = gym.subscribe(member, plan)
    other = other_gym.owner
    assert other_gym.get("/members")["total"] == 0
    assert other_gym.get("/payments") == []
    assert other_gym.client.get(f"/members/{member['id']}", headers=other).status_code == 404
    other_gym.post("/payments", {"subscription_id": sub["id"], "amount": "1", "method": "CASH",
                                 "idempotency_key": "x" * 10}, expect=404)
    other_gym.post("/subscriptions", {"member_id": member["id"], "plan_id": plan["id"],
                                      "idempotency_key": "y" * 10}, expect=404)
    assert other_gym.member()["member_code"] == "OT0001"  # same phone is fine in another gym


def test_roles_are_enforced_by_the_api(gym):
    trainer = gym.login("TRAINER")
    member = gym.member()
    assert gym.client.get("/members", headers=trainer).status_code == 403
    assert gym.client.get("/members", headers={}).status_code == 401


def test_freeze_and_resume_extends_expiry(db, gym):
    sub = gym.subscribe(gym.member(), gym.plan())
    gym.pay(sub)
    before = date.fromisoformat(gym.sub(sub)["expiry_date"])
    gym.post(f"/subscriptions/{sub['id']}/freeze", {"reason": "travel"})
    row = db.get(Subscription, uuid.UUID(sub["id"]), populate_existing=True)
    row.frozen_on -= timedelta(days=10)
    db.commit()
    gym.post(f"/subscriptions/{sub['id']}/resume")
    assert date.fromisoformat(gym.sub(sub)["expiry_date"]) == before + timedelta(days=10)


def expiring_in(db, gym, days, phone="9845012345"):
    member = gym.member(phone=phone)
    sub = gym.subscribe(member, gym.plan())
    gym.pay(sub)
    row = db.get(Subscription, uuid.UUID(sub["id"]), populate_existing=True)
    row.expiry_date = today(db, gym) + timedelta(days=days)
    db.commit()
    return member, sub


def reminders(db):
    return db.scalars(select(WhatsAppMessage).where(WhatsAppMessage.template_key.like("REMINDER%"))).all()


def test_each_reminder_is_queued_once(db, gym):
    for i, days in enumerate([7, 3, 1, 0, -3, 5]):
        expiring_in(db, gym, days, f"984501000{i}")
    business = db.get(Business, gym.id)
    assert queue_for_business(db, business, today(db, gym)) == 5  # 5 days out is not on the schedule
    assert queue_for_business(db, business, today(db, gym)) == 0
    assert len(reminders(db)) == 5


def test_no_reminder_after_opt_out_or_renewal(db, gym):
    opted_out, _ = expiring_in(db, gym, 7, "9845010001")
    db.get(Member, uuid.UUID(opted_out["id"]), populate_existing=True).whatsapp_opt_in = False
    db.commit()
    renewed, _ = expiring_in(db, gym, 3, "9845010002")
    gym.pay(gym.subscribe(renewed, gym.plan()))
    assert queue_for_business(db, db.get(Business, gym.id), today(db, gym)) == 0


def test_reminders_wait_for_the_gym_send_hour(db, gym):
    expiring_in(db, gym, 7)
    day = today(db, gym)
    early = datetime(day.year, day.month, day.day, 3, 0, tzinfo=timezone.utc)  # 08:30 in India
    assert run_due_reminders(db, early) == 0
    assert run_due_reminders(db, early + timedelta(hours=3)) == 1


def test_dry_run_is_never_reported_as_sent(db, gym):
    gym.pay(gym.subscribe(gym.member(), gym.plan()))
    whatsapp.process_queue(db)
    statuses = {m["status"] for m in gym.get("/whatsapp/messages")}
    assert statuses == {"SIMULATED"}
    assert gym.get("/dashboard")["kpis"]["whatsapp_sent"] == 0


def configure(gym):
    r = gym.client.put("/whatsapp/settings", headers=gym.owner, json={
        "phone_number_id": "111", "waba_id": "222", "access_token": "secret-token",
        "app_secret": "app-secret", "verify_token": "verify-me", "is_enabled": True})
    assert r.is_success, r.text
    assert "secret-token" not in r.text and "access_token_enc" not in r.text


def queue_test_message(gym):
    return gym.post("/whatsapp/test", {"phone": "9845099999", "template_key": "REMINDER_7_DAYS"})


@pytest.fixture()
def live(monkeypatch):
    monkeypatch.setattr(get_settings(), "whatsapp_dry_run", False)


def run_queue(db, handler):
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        whatsapp.process_queue(db, client=client)
    db.expire_all()
    return db.scalars(select(WhatsAppMessage)).one()


def test_send_success_then_signed_webhooks(db, gym, live):
    configure(gym)
    queue_test_message(gym)
    message = run_queue(db, lambda r: httpx.Response(200, json={"messages": [{"id": "wamid.1"}]}))
    assert message.status == "SENT"

    def hook(status, secret="app-secret"):
        raw = json.dumps({"entry": [{"changes": [{"value": {"statuses": [
            {"id": "wamid.1", "status": status}]}}]}]}).encode()
        sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        return gym.client.post(f"/whatsapp/webhook/{gym.id}", content=raw, headers={"x-hub-signature-256": sig})

    assert hook("read", "wrong").status_code == 401
    assert hook("read").is_success
    assert hook("delivered").is_success  # late event must not move the status backwards
    db.expire_all()
    assert db.scalars(select(WhatsAppMessage)).one().status == "READ"


def test_rate_limit_is_retried_later(db, gym, live):
    configure(gym)
    queue_test_message(gym)
    message = run_queue(db, lambda r: httpx.Response(429, json={}))
    assert message.status == "QUEUED" and message.attempts == 1


def test_ambiguous_failure_is_not_retried_and_raises_an_alert(db, gym, live):
    configure(gym)
    queue_test_message(gym)

    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    message = run_queue(db, timeout)
    assert message.status == "FAILED"
    assert gym.get("/notifications")[0]["kind"] == "WHATSAPP_FAILED"


def test_reply_stop_opts_member_out(db, gym):
    configure(gym)
    member = gym.member()
    raw = json.dumps({"entry": [{"changes": [{"value": {"messages": [
        {"from": "919845012345", "text": {"body": "STOP"}}]}}]}]}).encode()
    sig = "sha256=" + hmac.new(b"app-secret", raw, hashlib.sha256).hexdigest()
    assert gym.client.post(f"/whatsapp/webhook/{gym.id}", content=raw,
                           headers={"x-hub-signature-256": sig}).is_success
    assert gym.get(f"/members/{member['id']}")["member"]["whatsapp_opt_in"] is False


def test_receipt_refund_and_reports(gym):
    member = gym.member(phone="9845012346", full_name="=HYPERLINK(1)")
    sub = gym.subscribe(member, gym.plan())
    payment = gym.pay(sub)
    pdf = gym.client.get(f"/payments/{payment['id']}/receipt.pdf", headers=gym.owner)
    assert pdf.content.startswith(b"%PDF")
    gym.post(f"/payments/{payment['id']}/refunds/new", {"amount": "200", "reason": "goodwill"})
    gym.post(f"/payments/{payment['id']}/refunds/new", {"amount": "900", "reason": "too much"}, expect=409)
    assert float(gym.sub(sub)["balance"]) == 200
    assert gym.get("/dashboard")["kpis"]["monthly_revenue"] == 800
    for name in ("payments", "refunds", "expiring", "registrations"):
        assert gym.client.get(f"/reports/{name}.csv", headers=gym.owner).is_success
    assert "'=HYPERLINK" in gym.client.get("/members/export.csv", headers=gym.owner).text


@pytest.mark.parametrize("raw", [
    "postgres://u:p@h/db", "postgresql://u:p@h/db", ' "postgresql+psycopg://u:p@h/db" \n'])
def test_database_url_is_cleaned(raw):
    assert Settings(database_url=raw).database_url == "postgresql+psycopg://u:p@h/db"


def test_bad_database_url_is_reported_without_its_value():
    with pytest.raises(RuntimeError, match="DATABASE_URL") as error:
        make_engine("secret-value")
    assert "secret-value" not in str(error.value)


def test_total_paid_leaves_out_cancelled_memberships(gym):
    member = gym.member()
    total = lambda: float(gym.get(f"/members/{member['id']}")["total_paid"])

    def cancel(sub):
        gym.post(f"/subscriptions/{sub['id']}/cancel", {"reason": "test"})

    first = gym.subscribe(member, gym.plan())
    gym.pay(first)
    assert total() == 1000
    # A plan change carries the old money over, so it still counts.
    upgraded = gym.post(f"/subscriptions/{first['id']}/change-plan",
                        {"plan_id": gym.plan(12, "9000")["id"], "reason": "upgrade", "idempotency_key": "change-0002"})
    gym.pay(upgraded)
    assert total() == 9000
    cancel(upgraded)
    assert total() == 0


def test_renewed_member_leaves_the_expired_list(gym):
    member = gym.member()
    old = gym.subscribe(member, gym.plan())
    gym.pay(old)
    gym.post(f"/subscriptions/{old['id']}/adjust-dates",
             {"reason": "test", "start_date": "2020-01-01", "expiry_date": "2020-01-31"})
    expired = lambda: [s["id"] for s in gym.get("/subscriptions?status=EXPIRED")]
    assert expired() == [old["id"]]
    new = gym.subscribe(member, gym.plan(3, "2700"))
    assert expired() == [old["id"]]  # not paid yet
    gym.pay(new)
    assert expired() == []


def test_removed_member_leaves_the_lists_and_can_be_restored(gym):
    member = gym.member()
    sub = gym.subscribe(member, gym.plan())
    gym.pay(sub)
    gym.post(f"/members/{member['id']}/deactivate", expect=204)
    assert gym.get("/members")["total"] == 0
    assert gym.get("/members?status=DEACTIVATED")["total"] == 1
    assert gym.get("/subscriptions") == []
    assert gym.get("/dashboard")["kpis"]["total_members"] == 0
    assert gym.get(f"/members/{member['id']}")["payments"]  # money history stays
    gym.post(f"/members/{member['id']}/reactivate", expect=204)
    assert gym.get("/members")["total"] == 1


def test_permanently_removed_member_is_never_listed_again(gym):
    member = gym.member()
    sub = gym.subscribe(member, gym.plan())
    gym.pay(sub)
    gym.post(f"/members/{member['id']}/deactivate", expect=204)
    gym.post(f"/members/{member['id']}/erase", expect=204)
    assert gym.get("/members?status=DEACTIVATED")["total"] == 0
    assert gym.get("/members")["total"] == 0
    gym.post(f"/members/{member['id']}/reactivate", expect=409)
    assert gym.get("/payments")  # the money record stays


def test_removing_a_plan_keeps_the_memberships_sold_on_it(gym):
    member = gym.member()
    plan = gym.plan()
    sub = gym.subscribe(member, plan)
    gym.pay(sub)
    gym.post(f"/plans/{plan['id']}/remove", expect=204)
    assert plan["id"] not in [p["id"] for p in gym.get("/plans")]
    profile = gym.get(f"/members/{member['id']}")
    assert profile["current"]["plan_name"] == plan["name"]
    assert profile["current"]["plan_id"] is None
    assert gym.get("/payments")


def test_fully_refunded_payment_leaves_the_payment_lists(gym):
    member = gym.member()
    payment = gym.pay(gym.subscribe(member, gym.plan()))
    listed = lambda: [p["id"] for p in gym.get("/payments")]
    gym.post(f"/payments/{payment['id']}/refunds/new", {"amount": "200", "reason": "part"})
    assert listed() == [payment["id"]]  # part refund stays
    gym.post(f"/payments/{payment['id']}/refunds/new", {"amount": str(float(payment["amount"]) - 200), "reason": "rest"})
    assert listed() == []
    assert gym.get(f"/members/{member['id']}")["payments"] == []
    assert gym.client.get("/reports/refunds.csv", headers=gym.owner).text.count("BB-R") == 2


def test_receptionist_has_owner_access_except_staff_accounts(gym):
    gym.post("/plans", {"name": "Desk plan", "duration_value": 1, "price": "1"}, who=gym.desk)
    for path in ("/whatsapp/settings", "/settings", "/reports/payments.csv", "/members/export.csv"):
        assert gym.client.get(path, headers=gym.desk).status_code == 200, path
    assert gym.client.get("/staff", headers=gym.desk).status_code == 403
    owner_id = next(u["id"] for u in gym.get("/staff") if u["role"] == "OWNER")
    gym.post(f"/staff/{owner_id}/toggle", who=gym.desk, expect=403)
    gym.post("/staff", {"email": "new@example.com", "full_name": "New", "role": "RECEPTIONIST",
                        "password": "a-long-test-password"}, who=gym.desk, expect=403)


def test_disabled_staff_can_be_removed_and_the_email_reused(gym):
    desk = next(u for u in gym.get("/staff") if u["role"] == "RECEPTIONIST")
    gym.post(f"/staff/{desk['id']}/remove", expect=409)  # must be disabled first
    gym.post(f"/staff/{desk['id']}/toggle", expect=204)
    gym.post(f"/staff/{desk['id']}/remove", expect=204)
    assert desk["id"] not in [u["id"] for u in gym.get("/staff")]
    gym.post("/staff", {"email": desk["email"], "full_name": "Again", "role": "RECEPTIONIST",
                        "password": "a-long-test-password"})
