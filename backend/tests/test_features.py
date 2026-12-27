from app.services import whatsapp
from app.config import get_settings
import uuid
from datetime import timedelta
from types import SimpleNamespace as NS

from app.models import Business, Subscription
from app.routers import assistant
from app.deps import today_for

PW = "another-pass-123"


def paid_member(gym, phone="9845012345", **extra):
    member = gym.member(phone=phone, **extra)
    sub = gym.subscribe(member, gym.plan())
    gym.pay(sub)
    return member, sub


def sign_in(gym, email):
    r = gym.client.post("/auth/login", json={"email": email, "password": PW})
    assert r.is_success, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_first_run_setup_works_once(db, client):
    assert client.get("/auth/config").json()["needs_setup"] is True
    body = {"gym_name": "BLACK BULL", "full_name": "Owner", "email": "o@example.com", "password": PW}
    token = client.post("/auth/setup", json=body).json()["access_token"]
    assert len(client.get("/plans", headers={"Authorization": f"Bearer {token}"}).json()) == 4
    assert client.get("/auth/config").json()["needs_setup"] is False
    assert client.post("/auth/setup", json={**body, "email": "x@example.com"}).status_code == 403


def test_trainer_sees_only_assigned_members(gym):
    mine, other = gym.member(phone="9845012001"), gym.member(phone="9845012002")
    trainer = gym.post("/trainers", {"name": "Ravi", "compensation": "20000"})
    gym.post(f"/trainers/{trainer['id']}/assign", {"member_id": mine["id"]})
    email = f"ravi-{uuid.uuid4().hex[:6]}@example.com"
    gym.post(f"/trainers/{trainer['id']}/login", {"email": email, "password": PW})
    coach = sign_in(gym, email)
    assert [m["id"] for m in gym.get("/training/members", coach)] == [mine["id"]]
    plan = {"name": "Push", "exercises": [{"day": 1, "name": "Bench", "sets": 3, "reps": 10}]}
    gym.post(f"/training/members/{mine['id']}/workouts", plan, who=coach)
    gym.post(f"/training/members/{other['id']}/workouts", plan, who=coach, expect=404)
    assert gym.client.get("/payments", headers=coach).status_code == 403
    assert "compensation" not in gym.get("/trainers", gym.desk)[0]
    session = {"trainer_id": trainer["id"], "member_id": mine["id"], "starts_at": "2030-01-01T10:00:00+05:30"}
    gym.post("/sessions", session, who=coach)
    gym.post("/sessions", {**session, "starts_at": "2030-01-01T10:30:00+05:30"}, who=coach, expect=409)


def test_member_portal_shows_only_own_data(gym):
    member, _ = paid_member(gym, "9845012001")
    _, other_sub = paid_member(gym, "9845012002")
    email = f"m-{uuid.uuid4().hex[:6]}@example.com"
    gym.post(f"/members/{member['id']}/login", {"email": email, "password": PW})
    me = sign_in(gym, email)
    view = gym.get("/me/overview", me)
    assert view["member"]["member_code"] == member["member_code"] and len(view["subscriptions"]) == 1
    assert gym.client.get("/members", headers=me).status_code == 403
    other_payment = next(p for p in gym.get("/payments") if p["subscription_id"] == other_sub["id"])
    assert gym.client.get(f"/me/payments/{other_payment['id']}/receipt.pdf", headers=me).status_code == 404
    own = view["payments"][0]["id"]
    assert gym.client.get(f"/me/payments/{own}/receipt.pdf", headers=me).content.startswith(b"%PDF")


def test_qr_check_in(gym, other_gym):
    member, _ = paid_member(gym)
    code = gym.get(f"/attendance/qr/{member['id']}")["code"]
    assert gym.post("/attendance/qr", {"code": code})["action"] == "CHECKED_IN"
    assert gym.post("/attendance/qr", {"code": code})["action"] == "ALREADY_IN"
    gym.post("/attendance/qr", {"code": code[:-1] + ("0" if code[-1] != "0" else "1")}, expect=422)
    other_gym.post("/attendance/qr", {"code": code}, expect=422)
    assert gym.get("/attendance/insights")["frequent"][0]["visits"] == 1


def test_change_plan_gives_credit_and_replaces_on_payment(db, gym):
    member, sub = paid_member(gym)
    annual = gym.plan(12, "9000")
    credit = float(gym.get(f"/subscriptions/{sub['id']}/credit")["credit"])
    assert credit == 1000  # nothing used yet: all days remain
    new = gym.post(f"/subscriptions/{sub['id']}/change-plan",
                   {"plan_id": annual["id"], "reason": "upgrade", "idempotency_key": "change-0001"})
    assert float(new["final_amount"]) == 8000 and gym.sub(sub)["status"] == "ACTIVE"
    gym.pay(new)
    assert gym.sub(sub)["status"] == "CANCELLED"
    assert gym.sub(new)["start_date"] == str(today_for(db.get(Business, gym.id)))


def test_manual_link_offers_and_erase(gym):
    member = gym.member(marketing_opt_in=True)
    gym.member(phone="9845012999")
    gym.pay(gym.subscribe(member, gym.plan()))
    wrong = gym.client.post("/whatsapp/link", headers=gym.owner,
                            json={"member_id": member["id"], "template_key": "REMINDER_EXPIRY_DAY"})
    assert wrong.status_code == 409  # must not tell a member it expires today when it does not
    link = gym.post("/whatsapp/link", {"member_id": member["id"], "template_key": "REMINDER_7_DAYS"})["url"]
    assert link.startswith("https://api.whatsapp.com/send?phone=919845012345&text=")
    assert gym.post("/whatsapp/broadcast", {"offer": "20% off this week"})["queued"] == 1
    assert gym.post("/whatsapp/broadcast", {"offer": "20% off this week"})["queued"] == 0
    gym.post(f"/members/{member['id']}/erase", expect=409)
    gym.post(f"/members/{member['id']}/deactivate")
    gym.post(f"/members/{member['id']}/erase")
    erased = gym.get(f"/members/{member['id']}")
    assert erased["member"]["full_name"] == "Erased member" and len(erased["payments"]) == 1


def test_every_report_in_every_format(gym):
    member, _ = paid_member(gym)
    trainer = gym.post("/trainers", {"name": "Ravi"})
    gym.post(f"/trainers/{trainer['id']}/assign", {"member_id": member["id"]})
    for name in ("payments", "refunds", "daily_collection", "monthly_revenue", "active", "expired",
                 "expiring", "registrations", "attendance", "renewal_conversion", "trainers"):
        for fmt in ("csv", "xlsx", "pdf"):
            r = gym.client.get(f"/reports/{name}.{fmt}", headers=gym.owner)
            assert r.status_code == 200, (name, fmt, r.text)
    assert gym.client.get("/reports/payments.csv", headers=gym.desk).status_code == 403


class FakeClient:
    """Stands in for the Anthropic API: asks for one tool, then answers."""

    def __init__(self, tool, args):
        self.calls = []
        turns = [NS(stop_reason="tool_use", content=[NS(type="tool_use", id="t1", name=tool, input=args)]),
                 NS(stop_reason="end_turn", content=[NS(type="text", text="done")])]

        def create(**kwargs):
            self.calls.append(kwargs)
            return turns[len(self.calls) - 1]

        self.beta = NS(messages=NS(create=create))

    def result(self):
        return self.calls[-1]["messages"][-1]["content"][0]


def test_assistant_reads_only_own_gym_and_respects_role(monkeypatch, gym, other_gym):
    paid_member(gym)
    other_gym.member(phone="9845019999", full_name="Secret Person")
    fake = FakeClient("membership_summary", {})
    monkeypatch.setattr(assistant, "make_client", lambda: fake)
    assert gym.post("/assistant/ask", {"question": "how many?"})["answer"] == "done"
    assert '"total": 1' in fake.result()["content"]

    fake = FakeClient("revenue_between", {"start": "2000-01-01", "end": "2100-01-01"})
    assert gym.post("/assistant/ask", {"question": "revenue?"}, who=gym.desk)["answer"] == "done"
    assert fake.result()["is_error"] and "revenue_between" not in [t["name"] for t in fake.calls[0]["tools"]]


def test_messages_wait_for_manual_sending_without_meta(db, gym, monkeypatch):
    monkeypatch.setattr(get_settings(), "whatsapp_dry_run", False)
    gym.pay(gym.subscribe(gym.member(), gym.plan()))
    whatsapp.process_queue(db)
    waiting = gym.get("/whatsapp/messages")
    assert waiting and {m["status"] for m in waiting} == {"TO_SEND"}
    assert gym.post(f"/whatsapp/messages/{waiting[0]['id']}/open", {})["url"].startswith("https://api.whatsapp.com/send?phone=")
    again = gym.client.post(f"/whatsapp/messages/{waiting[0]['id']}/open", headers=gym.owner)
    assert again.status_code == 409


def test_bill_link_needs_verified_payment_and_consent(gym, monkeypatch):
    copies = []  # never touch the real clipboard from a test
    monkeypatch.setattr("app.services.clipboard.copy_file", lambda data, name: copies.append((data[:4], name)) or True)
    info = gym.get("/settings") | {"instagram_url": "https://www.instagram.com/example_gym"}
    assert gym.client.put("/settings", headers=gym.owner, json=info).is_success
    paid_member(gym)
    payment = gym.get("/payments")[0]
    before = len(gym.get("/whatsapp/messages"))
    preview = gym.post(f"/whatsapp/bill/{payment['id']}?preview=true", {})
    assert preview["filename"].endswith(".pdf") and "instagram.com" in preview["text"]
    assert len(gym.get("/whatsapp/messages")) == before and not copies
    sent = gym.post(f"/whatsapp/bill/{payment['id']}", {})
    assert sent["url"].startswith("https://api.whatsapp.com/send?phone=") and sent["filename"].endswith(".pdf")
    assert "instagram.com" in sent["url"] and sent["copied"] and copies == [(b"%PDF", sent["filename"])]
    paid_member(gym, phone="9845012888", whatsapp_opt_in=False)
    other = next(p for p in gym.get("/payments") if p["id"] != payment["id"])
    refused = gym.client.post(f"/whatsapp/bill/{other['id']}", headers=gym.owner)
    assert refused.status_code == 409


def test_custom_message_respects_consent_and_keeps_emojis(gym):
    gym.member(marketing_opt_in=True)
    gym.member(phone="9845012777")
    gym.member(phone="9845012666", whatsapp_opt_in=False)
    news = gym.post("/whatsapp/custom", {"text": "Hi {name} 💪", "audience": "ANNOUNCEMENT"})["recipients"]
    assert len(news) == 2 and "%F0%9F%92%AA" in news[0]["url"] and "%7Bname%7D" not in news[0]["url"]
    offer = gym.post("/whatsapp/custom", {"text": "20% off", "audience": "OFFER"})["recipients"]
    assert len(offer) == 1
    statuses = [m["status"] for m in gym.get("/whatsapp/messages")]
    assert statuses.count("TO_SEND") == 1 and statuses.count("SKIPPED") == 2
    assert gym.post(f"/whatsapp/messages/{offer[0]['id']}/open", {})["url"]
