"""Super admin: gym accounts. Exposes counts only, never member data."""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select

from ..db import set_tenant
from ..deps import Ctx, super_admin
from ..models import Business, Member
from ..schemas import GymIn
from ..services.common import audit
from ..services.onboarding import create_gym, create_user

router = APIRouter(prefix="/platform", tags=["platform"])


@router.get("/gyms")
def gyms(ctx: Ctx = Depends(super_admin)):
    set_tenant(ctx.db, bypass=True)
    counts = dict(ctx.db.execute(select(Member.business_id, func.count()).group_by(Member.business_id)).all())
    return [{"id": g.id, "name": g.name, "slug": g.slug, "saas_plan": g.saas_plan, "is_active": g.is_active,
             "members": counts.get(g.id, 0)} for g in ctx.db.scalars(select(Business).order_by(Business.name))]


@router.post("/gyms", status_code=201)
def add_gym(body: GymIn, ctx: Ctx = Depends(super_admin)):
    set_tenant(ctx.db, bypass=True)
    gym = create_gym(ctx.db, body.name, body.slug, body.member_prefix, body.saas_plan)
    create_user(ctx.db, gym.id, body.owner_email, body.owner_name, "OWNER",
                body.owner_password, body.owner_supabase_user_id)
    audit(ctx.db, gym.id, ctx.user.id, "CREATE", "business", gym.id)
    ctx.db.commit()
    return {"id": gym.id}


@router.post("/gyms/{gym_id}/toggle", status_code=204)
def toggle_gym(gym_id: uuid.UUID, ctx: Ctx = Depends(super_admin)):
    set_tenant(ctx.db, bypass=True)
    gym = ctx.db.get(Business, gym_id)
    if not gym:
        raise HTTPException(404, "Gym not found")
    gym.is_active = not gym.is_active
    audit(ctx.db, gym.id, ctx.user.id, "TOGGLE", "business", gym.id, active=gym.is_active)
    ctx.db.commit()
