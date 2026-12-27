from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db, set_tenant
from ..deps import Ctx, current_user
from ..models import Business, User
from ..services.onboarding import add_plans, create_gym, create_user
from ..schemas import ChangePasswordIn, LoginIn, SetupIn
from ..security import RateLimiter, hash_password, issue_token, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])
login_limit = RateLimiter(limit=8, seconds=300)
_DUMMY = hash_password("timing-equaliser")


@router.get("/config")
def config(request: Request, db: Session = Depends(get_db)):
    set_tenant(db, bypass=True)
    return {"mode": get_settings().auth_mode, "needs_setup": _can_setup(request, db)}


def _can_setup(request: Request, db: Session) -> bool:
    """First-run setup: only on a development machine, from that machine, while no gym exists."""
    s = get_settings()
    host = request.client.host if request.client else ""
    return (s.auth_mode == "local" and s.app_env != "production"
            and host in ("127.0.0.1", "::1", "testclient")
            and db.scalar(select(Business.id).limit(1)) is None)


@router.post("/setup", status_code=201)
def setup(body: SetupIn, request: Request, db: Session = Depends(get_db)):
    set_tenant(db, bypass=True)
    if not _can_setup(request, db):
        raise HTTPException(403, "Setup has already been completed")
    gym = create_gym(db, body.gym_name, "black-bull", "BB")
    user = create_user(db, gym.id, body.email, body.full_name, "OWNER", body.password)
    add_plans(db, gym)
    db.commit()
    return {"access_token": issue_token(user.id, user.token_version)}


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    if get_settings().auth_mode != "local":
        raise HTTPException(400, "Sign in with Supabase Auth")
    email = body.email.lower()
    login_limit.check(f"{request.client.host if request.client else ''}:{email}")
    set_tenant(db, bypass=True)
    user = db.scalar(select(User).where(User.email == email))
    ok = verify_password(body.password, user.password_hash if user else _DUMMY)
    if not (user and ok and user.is_active):
        raise HTTPException(401, "Incorrect email or password")
    return {"access_token": issue_token(user.id, user.token_version)}


@router.get("/me")
def me(ctx: Ctx = Depends(current_user)):
    b = ctx.business
    return {
        "email": ctx.user.email, "full_name": ctx.user.full_name, "roles": sorted(ctx.roles),
        "business": b and {"id": b.id, "name": b.name, "currency": b.currency, "timezone": b.timezone},
        "whatsapp_dry_run": get_settings().whatsapp_dry_run,
    }


@router.post("/change-password", status_code=204)
def change_password(body: ChangePasswordIn, ctx: Ctx = Depends(current_user)):
    if get_settings().auth_mode != "local":
        raise HTTPException(400, "Use Supabase password recovery")
    login_limit.check(f"pw:{ctx.user.id}")
    if not verify_password(body.current_password, ctx.user.password_hash):
        raise HTTPException(403, "Current password is incorrect")
    ctx.user.password_hash = hash_password(body.new_password)
    ctx.user.token_version += 1  # signs out other sessions
    ctx.db.commit()
