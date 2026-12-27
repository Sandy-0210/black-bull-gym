"""Trainers, sessions, workout plans and the member's own portal."""
import uuid
from datetime import timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import delete, select

from ..deps import Ctx, get_owned, owner, require, staff
from ..models import (
    Attendance, Member, Payment, Subscription, Trainer, TrainerAssignment, TrainingSession,
    WorkoutExercise, WorkoutPlan, WorkoutProgress, utcnow,
)
from ..schemas import (
    AssignIn, ConsentIn, LoginCreateIn, SessionIn, SessionStatusIn, TrainerIn, WorkoutIn,
)
from ..db import set_tenant
from ..services.common import audit, row_dict
from ..services.onboarding import create_user
from ..services.subscriptions import amount_paid, effective_status
from .memberships import receipt
from .operations import qr_code_for

router = APIRouter()
coach = require("OWNER", "TRAINER")
member_only = require("MEMBER")


def _trainer_for(ctx: Ctx) -> Trainer | None:
    return ctx.db.scalar(select(Trainer).where(
        Trainer.business_id == ctx.business_id, Trainer.user_id == ctx.user.id, Trainer.deleted_at.is_(None)))


def _visible_member(ctx: Ctx, member_id: uuid.UUID) -> Member:
    """Owners see everyone; trainers only the members assigned to them."""
    member = get_owned(ctx, Member, member_id, "Member")
    if not ctx.is_owner:
        trainer = _trainer_for(ctx)
        if not trainer or not ctx.db.scalar(select(TrainerAssignment.id).where(
                TrainerAssignment.trainer_id == trainer.id, TrainerAssignment.member_id == member.id)):
            raise HTTPException(404, "Member not found")
    return member


# ---- trainers --------------------------------------------------------------

def _trainer_view(ctx: Ctx, trainer: Trainer) -> dict:
    data = row_dict(trainer, exclude=("compensation", "user_id", "deleted_at"))
    data["has_login"] = trainer.user_id is not None
    if ctx.is_owner:
        data["compensation"] = trainer.compensation
    data["members"] = [{"id": m.id, "full_name": m.full_name, "member_code": m.member_code}
                       for m in ctx.db.scalars(select(Member).join(
                           TrainerAssignment, TrainerAssignment.member_id == Member.id)
                           .where(TrainerAssignment.trainer_id == trainer.id).order_by(Member.full_name))]
    return data


@router.get("/trainers")
def trainers(ctx: Ctx = Depends(require("OWNER", "RECEPTIONIST", "TRAINER"))):
    query = select(Trainer).where(Trainer.business_id == ctx.business_id, Trainer.deleted_at.is_(None))
    if "TRAINER" in ctx.roles:
        query = query.where(Trainer.user_id == ctx.user.id)
    return [_trainer_view(ctx, t) for t in ctx.db.scalars(query.order_by(Trainer.name))]


@router.post("/trainers", status_code=201)
def add_trainer(body: TrainerIn, ctx: Ctx = Depends(owner)):
    trainer = Trainer(business_id=ctx.business_id, **body.model_dump())
    ctx.db.add(trainer)
    ctx.db.flush()
    audit(ctx.db, ctx.business_id, ctx.user.id, "CREATE", "trainer", trainer.id)
    ctx.db.commit()
    return _trainer_view(ctx, trainer)


@router.put("/trainers/{trainer_id}")
def edit_trainer(trainer_id: uuid.UUID, body: TrainerIn, ctx: Ctx = Depends(owner)):
    trainer = get_owned(ctx, Trainer, trainer_id, "Trainer")
    for key, value in body.model_dump().items():
        setattr(trainer, key, value)
    audit(ctx.db, ctx.business_id, ctx.user.id, "UPDATE", "trainer", trainer.id)
    ctx.db.commit()
    return _trainer_view(ctx, trainer)


@router.post("/trainers/{trainer_id}/login", status_code=201)
def trainer_login(trainer_id: uuid.UUID, body: LoginCreateIn, ctx: Ctx = Depends(owner)):
    trainer = get_owned(ctx, Trainer, trainer_id, "Trainer", lock=True)
    if trainer.user_id:
        raise HTTPException(409, "This trainer already has a login")
    set_tenant(ctx.db, ctx.business_id, bypass=True)
    user = create_user(ctx.db, ctx.business_id, body.email, trainer.name, "TRAINER",
                       body.password, body.supabase_user_id)
    trainer.user_id = user.id
    audit(ctx.db, ctx.business_id, ctx.user.id, "CREATE_LOGIN", "trainer", trainer.id)
    ctx.db.commit()


@router.post("/trainers/{trainer_id}/assign", status_code=201)
def assign(trainer_id: uuid.UUID, body: AssignIn, ctx: Ctx = Depends(owner)):
    trainer = get_owned(ctx, Trainer, trainer_id, "Trainer")
    member = get_owned(ctx, Member, body.member_id, "Member")
    # one trainer per member
    ctx.db.execute(delete(TrainerAssignment).where(TrainerAssignment.member_id == member.id))
    ctx.db.add(TrainerAssignment(business_id=ctx.business_id, trainer_id=trainer.id, member_id=member.id))
    audit(ctx.db, ctx.business_id, ctx.user.id, "ASSIGN", "member", member.id, trainer=str(trainer.id))
    ctx.db.commit()


@router.post("/trainers/{trainer_id}/unassign", status_code=204)
def unassign(trainer_id: uuid.UUID, body: AssignIn, ctx: Ctx = Depends(owner)):
    ctx.db.execute(delete(TrainerAssignment).where(
        TrainerAssignment.business_id == ctx.business_id, TrainerAssignment.trainer_id == trainer_id,
        TrainerAssignment.member_id == body.member_id))
    ctx.db.commit()


# ---- sessions --------------------------------------------------------------

def _sessions(ctx: Ctx, *where) -> list[dict]:
    rows = ctx.db.execute(select(TrainingSession, Trainer.name, Member.full_name)
                          .join(Trainer, Trainer.id == TrainingSession.trainer_id)
                          .join(Member, Member.id == TrainingSession.member_id)
                          .where(TrainingSession.business_id == ctx.business_id,
                                 TrainingSession.starts_at >= utcnow() - timedelta(days=7), *where)
                          .order_by(TrainingSession.starts_at).limit(300))
    return [{**row_dict(s), "trainer_name": t, "member_name": m} for s, t, m in rows]


@router.get("/sessions")
def sessions(ctx: Ctx = Depends(require("OWNER", "RECEPTIONIST", "TRAINER"))):
    if "TRAINER" in ctx.roles:
        trainer = _trainer_for(ctx)
        return _sessions(ctx, TrainingSession.trainer_id == trainer.id) if trainer else []
    return _sessions(ctx)


@router.post("/sessions", status_code=201)
def book(body: SessionIn, ctx: Ctx = Depends(coach)):
    trainer = get_owned(ctx, Trainer, body.trainer_id, "Trainer", lock=True)
    if not ctx.is_owner and trainer.user_id != ctx.user.id:
        raise HTTPException(403, "You can only book your own sessions")
    member = _visible_member(ctx, body.member_id)
    starts = body.starts_at.astimezone(timezone.utc)  # stored and compared in UTC
    end = starts + timedelta(minutes=body.duration_minutes)
    for other in ctx.db.scalars(select(TrainingSession).where(
            TrainingSession.trainer_id == trainer.id, TrainingSession.status == "SCHEDULED",
            TrainingSession.starts_at.between(starts - timedelta(hours=8), end))):
        start = other.starts_at if other.starts_at.tzinfo else other.starts_at.replace(tzinfo=timezone.utc)
        if start < end and start + timedelta(minutes=other.duration_minutes) > starts:
            raise HTTPException(409, "The trainer already has a session at that time")
    data = body.model_dump()
    data.update(trainer_id=trainer.id, member_id=member.id, starts_at=starts)
    session = TrainingSession(business_id=ctx.business_id, **data)
    ctx.db.add(session)
    ctx.db.commit()
    return row_dict(session)


@router.post("/sessions/{session_id}/status", status_code=204)
def session_status(session_id: uuid.UUID, body: SessionStatusIn, ctx: Ctx = Depends(coach)):
    session = get_owned(ctx, TrainingSession, session_id, "Session")
    if not ctx.is_owner:
        trainer = _trainer_for(ctx)
        if not trainer or session.trainer_id != trainer.id:
            raise HTTPException(404, "Session not found")
    session.status = body.status
    ctx.db.commit()


# ---- workout plans ---------------------------------------------------------

@router.get("/training/members")
def training_members(ctx: Ctx = Depends(coach)):
    query = select(Member).where(Member.business_id == ctx.business_id, Member.is_active)
    if not ctx.is_owner:
        trainer = _trainer_for(ctx)
        if not trainer:
            return []
        query = query.join(TrainerAssignment, TrainerAssignment.member_id == Member.id).where(
            TrainerAssignment.trainer_id == trainer.id)
    return [{"id": m.id, "full_name": m.full_name, "member_code": m.member_code}
            for m in ctx.db.scalars(query.order_by(Member.full_name))]


def workouts_for(ctx: Ctx, member_id: uuid.UUID) -> list[dict]:
    result = []
    since = ctx.today() - timedelta(days=90)
    for plan in ctx.db.scalars(select(WorkoutPlan).where(WorkoutPlan.member_id == member_id)
                               .order_by(WorkoutPlan.created_at.desc())):
        exercises = ctx.db.scalars(select(WorkoutExercise).where(WorkoutExercise.plan_id == plan.id)
                                   .order_by(WorkoutExercise.day, WorkoutExercise.created_at)).all()
        done = ctx.db.scalars(select(WorkoutProgress).where(
            WorkoutProgress.exercise_id.in_([e.id for e in exercises]),
            WorkoutProgress.completed_on >= since)).all()
        result.append({**row_dict(plan), "exercises": [{
            **row_dict(e), "completions": sum(d.exercise_id == e.id for d in done),
            "done_today": any(d.exercise_id == e.id and d.completed_on == ctx.today() for d in done),
        } for e in exercises]})
    return result


@router.get("/training/members/{member_id}/workouts")
def member_workouts(member_id: uuid.UUID, ctx: Ctx = Depends(coach)):
    return workouts_for(ctx, _visible_member(ctx, member_id).id)


@router.post("/training/members/{member_id}/workouts", status_code=201)
def create_workout(member_id: uuid.UUID, body: WorkoutIn, ctx: Ctx = Depends(coach)):
    member = _visible_member(ctx, member_id)
    if body.start_date and body.end_date and body.end_date < body.start_date:
        raise HTTPException(422, "End date cannot be before the start date")
    trainer = _trainer_for(ctx)
    plan = WorkoutPlan(business_id=ctx.business_id, member_id=member.id, trainer_id=trainer and trainer.id,
                       **body.model_dump(exclude={"exercises"}))
    ctx.db.add(plan)
    ctx.db.flush()
    for item in body.exercises:
        ctx.db.add(WorkoutExercise(business_id=ctx.business_id, plan_id=plan.id, **item.model_dump()))
        ctx.db.flush()
    ctx.db.commit()
    return {"id": plan.id}


@router.post("/training/workouts/{plan_id}/delete", status_code=204)
def delete_workout(plan_id: uuid.UUID, ctx: Ctx = Depends(coach)):
    plan = get_owned(ctx, WorkoutPlan, plan_id, "Workout plan")
    _visible_member(ctx, plan.member_id)
    ids = select(WorkoutExercise.id).where(WorkoutExercise.plan_id == plan.id)
    ctx.db.execute(delete(WorkoutProgress).where(WorkoutProgress.exercise_id.in_(ids)))
    ctx.db.execute(delete(WorkoutExercise).where(WorkoutExercise.plan_id == plan.id))
    ctx.db.delete(plan)
    ctx.db.commit()


def _mark_done(ctx: Ctx, exercise: WorkoutExercise) -> None:
    if not ctx.db.scalar(select(WorkoutProgress.id).where(
            WorkoutProgress.exercise_id == exercise.id, WorkoutProgress.completed_on == ctx.today())):
        ctx.db.add(WorkoutProgress(business_id=ctx.business_id, exercise_id=exercise.id, completed_on=ctx.today()))
    ctx.db.commit()


@router.post("/training/exercises/{exercise_id}/done", status_code=204)
def coach_done(exercise_id: uuid.UUID, ctx: Ctx = Depends(coach)):
    exercise = get_owned(ctx, WorkoutExercise, exercise_id, "Exercise")
    _visible_member(ctx, ctx.db.get(WorkoutPlan, exercise.plan_id).member_id)
    _mark_done(ctx, exercise)


# ---- member portal ---------------------------------------------------------

def _self(ctx: Ctx) -> Member:
    member = ctx.db.scalar(select(Member).where(
        Member.business_id == ctx.business_id, Member.user_id == ctx.user.id))
    if not member:
        raise HTTPException(404, "No membership is linked to this login")
    return member


@router.get("/me/overview")
def overview(ctx: Ctx = Depends(member_only)):
    member, db, today = _self(ctx), ctx.db, ctx.today()
    subs = db.scalars(select(Subscription).where(Subscription.member_id == member.id)
                      .order_by(Subscription.created_at.desc())).all()
    final = max((s.expiry_date for s in subs if s.status in ("ACTIVE", "FROZEN")), default=None)
    return {
        "member": {k: getattr(member, k) for k in (
            "full_name", "member_code", "phone", "email", "registration_date", "whatsapp_opt_in", "marketing_opt_in")},
        "qr_code": qr_code_for(ctx.business_id, member.id),
        "expiry_date": final, "remaining_days": (final - today).days if final else None,
        "subscriptions": [{
            "id": s.id, "plan_name": s.plan_name, "start_date": s.start_date, "expiry_date": s.expiry_date,
            "status": effective_status(s, today), "final_amount": s.final_amount,
            "balance": 0 if s.status == "CANCELLED" else max(s.final_amount - amount_paid(db, s), Decimal(0)),
        } for s in subs],
        "payments": [{k: getattr(p, k) for k in ("id", "payment_date", "amount", "method", "status", "receipt_number")}
                     for p in db.scalars(select(Payment).where(Payment.member_id == member.id)
                                         .order_by(Payment.created_at.desc()))],
        "attendance": [{"visit_date": a.visit_date, "check_in_at": a.check_in_at, "check_out_at": a.check_out_at}
                       for a in db.scalars(select(Attendance).where(Attendance.member_id == member.id)
                                           .order_by(Attendance.check_in_at.desc()).limit(60))],
        "workouts": workouts_for(ctx, member.id),
        "sessions": _sessions(ctx, TrainingSession.member_id == member.id),
    }


@router.get("/me/payments/{payment_id}/receipt.pdf")
def own_receipt(payment_id: uuid.UUID, ctx: Ctx = Depends(member_only)) -> Response:
    if get_owned(ctx, Payment, payment_id, "Payment").member_id != _self(ctx).id:
        raise HTTPException(404, "Payment not found")
    return receipt(payment_id, ctx)


@router.post("/me/exercises/{exercise_id}/done", status_code=204)
def own_done(exercise_id: uuid.UUID, ctx: Ctx = Depends(member_only)):
    exercise = get_owned(ctx, WorkoutExercise, exercise_id, "Exercise")
    if ctx.db.get(WorkoutPlan, exercise.plan_id).member_id != _self(ctx).id:
        raise HTTPException(404, "Exercise not found")
    _mark_done(ctx, exercise)


@router.put("/me/consent", status_code=204)
def consent(body: ConsentIn, ctx: Ctx = Depends(member_only)):
    member = _self(ctx)
    if body.whatsapp_opt_in != member.whatsapp_opt_in:
        member.whatsapp_opt_in = body.whatsapp_opt_in
        if body.whatsapp_opt_in:
            member.whatsapp_opt_in_at, member.whatsapp_opt_out_at = utcnow(), None
        else:
            member.whatsapp_opt_out_at = utcnow()
    member.marketing_opt_in = body.marketing_opt_in and body.whatsapp_opt_in
    audit(ctx.db, ctx.business_id, ctx.user.id, "CONSENT", "member", member.id,
          whatsapp=member.whatsapp_opt_in, marketing=member.marketing_opt_in)
    ctx.db.commit()
