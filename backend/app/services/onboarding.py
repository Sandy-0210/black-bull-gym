from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select

from ..config import get_settings
from ..models import Business, BusinessSettings, MembershipPlan, User, UserRole
from ..security import hash_password
from .whatsapp import install_defaults


def create_user(db, business_id, email, full_name, role, password=None, supabase_user_id=None) -> User:
    email = email.lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "A user with this email already exists")
    user = User(business_id=business_id, email=email, full_name=full_name)
    if get_settings().auth_mode == "local":
        if not password:
            raise HTTPException(422, "A password is required")
        user.password_hash = hash_password(password)
    else:
        if not supabase_user_id:
            raise HTTPException(422, "Create the user in Supabase Auth first, then pass their user id")
        user.auth_provider_id = str(supabase_user_id)
    db.add(user)
    db.flush()
    db.add(UserRole(business_id=business_id, user_id=user.id, role=role))
    return user


def create_gym(db, name, slug, member_prefix, saas_plan="STARTER") -> Business:
    if db.scalar(select(Business.id).where(Business.slug == slug)):
        raise HTTPException(409, "That gym slug is taken")
    business = Business(name=name, slug=slug, member_prefix=member_prefix, saas_plan=saas_plan)
    db.add(business)
    db.flush()
    db.add(BusinessSettings(business_id=business.id))
    install_defaults(db, business.id)
    return business


SAMPLE_PLANS = [("Monthly", 1, 1000), ("Quarterly", 3, 2700), ("Half Yearly", 6, 5000), ("Annual", 12, 9000)]


def add_plans(db, gym):
    """Starting prices; the owner edits them in Membership Plans."""
    plans = [MembershipPlan(business_id=gym.id, name=n, duration_value=m, duration_unit="MONTH", price=Decimal(p))
             for n, m, p in SAMPLE_PLANS]
    db.add_all(plans)
    db.flush()
    return plans
