import uuid
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db, set_tenant
from .models import Business, User, UserRole
from .security import decode_token

bearer = HTTPBearer(auto_error=False)


@dataclass
class Ctx:
    db: Session
    user: User
    roles: set[str]
    business: Business | None

    @property
    def business_id(self) -> uuid.UUID:
        return self.business.id

    @property
    def can_manage(self) -> bool:
        """The receptionist has the owner's access; only disabling logins and adding owners stay with the owner."""
        return bool(self.roles & {"OWNER", "RECEPTIONIST"})

    def today(self) -> date:
        return today_for(self.business)


def today_for(business: Business) -> date:
    return datetime.now(ZoneInfo(business.timezone)).date()


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
) -> Ctx:
    if creds is None:
        raise HTTPException(401, "Sign in required")
    claims = decode_token(creds.credentials)
    set_tenant(db, bypass=True)  # identity lookup happens before the gym is known
    if get_settings().auth_mode == "local":
        try:
            user = db.get(User, uuid.UUID(claims["sub"]))
        except ValueError:
            user = None
        if user and claims.get("ver") != user.token_version:
            user = None
    else:
        user = db.scalar(select(User).where(User.auth_provider_id == claims["sub"]))
    if not user or not user.is_active:
        raise HTTPException(401, "Account not available")
    roles = set(db.scalars(select(UserRole.role).where(UserRole.user_id == user.id)))
    business = db.get(Business, user.business_id) if user.business_id else None
    if business and not business.is_active:
        raise HTTPException(403, "This gym account is suspended")
    return Ctx(db, user, roles, business)


def require(*allowed: str):
    """Gym-scoped access. The tenant always comes from the signed-in user, never the request."""

    def dependency(ctx: Ctx = Depends(current_user)) -> Ctx:
        if not ctx.business or not ctx.roles & set(allowed):
            raise HTTPException(403, "You do not have permission for this action")
        set_tenant(ctx.db, ctx.business.id)
        return ctx

    return dependency


def super_admin(ctx: Ctx = Depends(current_user)) -> Ctx:
    if "SUPER_ADMIN" not in ctx.roles:
        raise HTTPException(403, "Super admin only")
    return ctx


owner_only = require("OWNER")
staff = require("OWNER", "RECEPTIONIST")


def get_owned(ctx: Ctx, model, row_id, label: str = "Record", lock: bool = False):
    query = select(model).where(model.id == row_id, model.business_id == ctx.business_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    row = ctx.db.scalar(query)
    if row is None:
        raise HTTPException(404, f"{label} not found")
    return row
