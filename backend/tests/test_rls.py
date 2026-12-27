"""Proves the database itself separates gyms. Runs only against PostgreSQL."""
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.db import SessionLocal, engine, set_tenant
from app.models import Member

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="needs PostgreSQL")


def test_row_level_security_hides_other_gyms(gym, other_gym):
    gym.member()
    other_gym.member()
    with SessionLocal() as session:
        assert session.scalars(select(Member)).all() == []  # no gym stated: nothing visible
        set_tenant(session, gym.id)
        assert [m.business_id for m in session.scalars(select(Member))] == [gym.id]  # no WHERE clause
        with pytest.raises(DBAPIError):
            session.execute(text("update members set business_id = :b"), {"b": other_gym.id})
        session.rollback()
        with pytest.raises(DBAPIError):
            session.execute(text("delete from audit_logs"))
