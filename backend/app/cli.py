"""Setup commands.

  python -m app.cli init-db                      (local SQLite only; use supabase/migrations for PostgreSQL)
  python -m app.cli create-gym --email you@x.com (creates BLACK BULL and its owner)
  python -m app.cli create-super-admin --email you@x.com
  python -m app.cli demo                         (local demo data with generated passwords)
"""
import argparse
import getpass
import secrets
import uuid
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from .config import get_settings
from .db import Base, SessionLocal, engine, set_tenant
from .deps import today_for
from .models import Business, Member, Payment, Subscription, utcnow
from .services.onboarding import add_plans, create_gym, create_user
from .services.subscriptions import expiry_for

def demo(db):
    if get_settings().app_env == "production" or engine.dialect.name != "sqlite":
        raise SystemExit("Demo data is only for a local SQLite database")
    if db.scalar(select(Business.id)):
        raise SystemExit("The database already has a gym; delete blackbull.db to start again")
    password = secrets.token_urlsafe(12)
    gym = create_gym(db, "BLACK BULL", "black-bull", "BB")
    create_user(db, gym.id, "owner@blackbull.example.com", "Demo Owner", "OWNER", password)
    create_user(db, gym.id, "desk@blackbull.example.com", "Demo Reception", "RECEPTIONIST", password)
    plans = add_plans(db, gym)
    today = today_for(gym)
    names = ["Arjun Rao", "Priya Nair", "Karthik Iyer", "Sneha Reddy", "Vikram Singh", "Meera Das",
             "Rahul Menon", "Ananya Shah", "Imran Ali", "Divya Kumar", "Suresh Babu", "Neha Gupta"]
    offsets = [7, 3, 1, 0, -3, -20, 25, 60, 150, 5, 300, None]  # days until expiry
    for i, (name, offset) in enumerate(zip(names, offsets), 1):
        number = f"+9198450{i:05d}"
        registered = today - timedelta(days=(i * 11) % 150)
        member = Member(business_id=gym.id, member_code=f"BB{i:04d}", full_name=name, phone=number,
                        whatsapp_number=number, registration_date=registered, whatsapp_opt_in=i % 5 != 0)
        db.add(member)
        db.flush()
        plan = plans[i % 4]
        sub = Subscription(business_id=gym.id, member_id=member.id, plan_id=plan.id, plan_name=plan.name,
                           duration_value=plan.duration_value, duration_unit="MONTH", original_price=plan.price,
                           final_amount=plan.price, status="PENDING_PAYMENT", idempotency_key=str(uuid.uuid4()))
        if offset is not None:
            sub.expiry_date = today + timedelta(days=offset)
            sub.start_date = sub.expiry_date - (expiry_for(today, plan.duration_value, "MONTH") - today)
            sub.status, sub.activated_at = "ACTIVE", utcnow() - timedelta(days=(i * 13) % 150)
        db.add(sub)
        db.flush()
        if offset is not None:
            db.add(Payment(business_id=gym.id, member_id=member.id, subscription_id=sub.id, amount=plan.price,
                           payment_date=today - timedelta(days=(i * 13) % 150), method="CASH", status="VERIFIED",
                           receipt_number=f"BB-R{i:05d}", idempotency_key=str(uuid.uuid4())))
    gym.member_seq, gym.receipt_seq = len(names), len(names)
    db.commit()
    creds = Path(".demo-credentials")
    creds.write_text("Local demo only\nowner@blackbull.example.com\ndesk@blackbull.example.com\n"
                     f"password: {password}\n")
    creds.chmod(0o600)
    print(f"Demo ready.\n  Owner:     owner@blackbull.example.com\n  Reception: desk@blackbull.example.com\n"
          f"  Password:  saved in backend/.demo-credentials")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["init-db", "create-gym", "create-super-admin", "demo"])
    parser.add_argument("--email")
    parser.add_argument("--name", default="Owner")
    parser.add_argument("--supabase-user-id")
    args = parser.parse_args()
    if args.command in ("init-db", "demo") and engine.dialect.name == "sqlite":
        Base.metadata.create_all(engine)
    if args.command == "init-db":
        print("Tables ready" if engine.dialect.name == "sqlite" else "Run the SQL in supabase/migrations instead")
        return
    with SessionLocal() as db:
        set_tenant(db, bypass=True)
        if args.command == "demo":
            return demo(db)
        if not args.email:
            parser.error("--email is required")
        password = None
        if get_settings().auth_mode == "local":
            password = getpass.getpass("Password (10+ characters): ")
            if len(password) < 10:
                parser.error("Password too short")
        if args.command == "create-super-admin":
            create_user(db, None, args.email, args.name, "SUPER_ADMIN", password, args.supabase_user_id)
        else:
            gym = create_gym(db, "BLACK BULL", "black-bull", "BB")
            create_user(db, gym.id, args.email, args.name, "OWNER", password, args.supabase_user_id)
            add_plans(db, gym)
        db.commit()
        print("Created")


if __name__ == "__main__":
    main()
