import os
import tempfile
import uuid

_tmp = tempfile.mkdtemp()
os.environ.update(DATABASE_URL=os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_tmp}/test.db"),
                  WHATSAPP_DRY_RUN="true", UPLOAD_DIR=f"{_tmp}/uploads", AUTH_MODE="local",
                  APP_ENV="test", ENCRYPTION_KEY="", SUPABASE_SERVICE_ROLE_KEY="")

import pytest  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine, set_tenant  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import auth as auth_router, whatsapp as wa_router  # noqa: E402
from app.services.onboarding import create_gym, create_user  # noqa: E402

PASSWORD = "test-password-123"


@pytest.fixture()
def db():
    if engine.dialect.name == "sqlite":
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
    else:  # PostgreSQL: the app role cannot truncate, so use the admin connection
        admin = create_engine(os.environ["TEST_ADMIN_URL"])
        with admin.begin() as conn:
            conn.execute(text("truncate " + ", ".join(Base.metadata.tables) + " cascade"))
        admin.dispose()
    auth_router.login_limit.hits.clear()
    wa_router.send_limit.hits.clear()
    with SessionLocal() as session:
        set_tenant(session, bypass=True)
        yield session


class Gym:
    def __init__(self, db, client, prefix):
        slug = f"{prefix.lower()}-{uuid.uuid4().hex[:8]}"
        self.client = client
        business = create_gym(db, f"{prefix} Gym", slug, prefix)
        self.id = business.id
        self.emails = {r: f"{r.lower()}@{slug}.example.com" for r in ("OWNER", "RECEPTIONIST", "TRAINER")}
        for role, email in self.emails.items():
            create_user(db, business.id, email, role.title(), role, PASSWORD)
        db.commit()
        self.owner = self.login("OWNER")
        self.desk = self.login("RECEPTIONIST")

    def login(self, role):
        r = self.client.post("/auth/login", json={"email": self.emails[role], "password": PASSWORD})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def post(self, path, body=None, who=None, expect=None):
        r = self.client.post(path, json=body, headers=who or self.owner)
        assert r.status_code == expect if expect else r.is_success, f"{r.status_code} {r.text}"
        return r.json() if r.content else None

    def get(self, path, who=None):
        r = self.client.get(path, headers=who or self.owner)
        assert r.is_success, r.text
        return r.json()

    def member(self, phone="9845012345", **extra):
        return self.post("/members", {"full_name": "Asha Rao", "phone": phone, "whatsapp_opt_in": True, **extra})

    def plan(self, months=1, price="1000", **extra):
        return self.post("/plans", {"name": f"{months}M", "duration_value": months, "price": price, **extra})

    def subscribe(self, member, plan, expect=None, **extra):
        return self.post("/subscriptions", {"member_id": member["id"], "plan_id": plan["id"],
                                            "idempotency_key": str(uuid.uuid4()), **extra}, expect=expect)

    def pay(self, sub, amount=None, expect=None, who=None, **extra):
        return self.post("/payments", {"subscription_id": sub["id"], "amount": amount or sub["final_amount"],
                                       "method": "CASH", "idempotency_key": str(uuid.uuid4()), **extra},
                         expect=expect, who=who)

    def sub(self, sub):
        return next(s for s in self.get("/subscriptions") if s["id"] == sub["id"])


@pytest.fixture()
def client(db):
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def gym(db, client):
    return Gym(db, client, "BB")


@pytest.fixture()
def other_gym(db, client):
    return Gym(db, client, "OT")
