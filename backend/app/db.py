from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def make_engine(url: str):
    kwargs = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    try:
        engine = create_engine(url, **kwargs)
    except (ArgumentError, ValueError):
        # "from None": the original error could put the password in the logs
        raise RuntimeError(
            "DATABASE_URL is not a valid database URL. Expected "
            "postgresql+psycopg://USER:PASSWORD@HOST:5432/DBNAME") from None
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _fk_on(conn, _):
            conn.execute("PRAGMA foreign_keys=ON")
    return engine


engine = make_engine(get_settings().database_url)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def _apply_tenant(connection, info: dict) -> None:
    """Tell PostgreSQL row level security who is asking (transaction-local)."""
    if connection.dialect.name != "postgresql":
        return
    connection.execute(
        text("select set_config('app.business_id', :b, true), set_config('app.bypass', :s, true)"),
        {"b": str(info.get("business_id") or ""), "s": "on" if info.get("bypass") else "off"},
    )


@event.listens_for(Session, "after_begin")
def _after_begin(session, _transaction, connection):
    _apply_tenant(connection, session.info)


def set_tenant(session: Session, business_id=None, bypass: bool = False) -> None:
    session.info["business_id"] = business_id
    session.info["bypass"] = bypass
    if session.in_transaction():
        _apply_tenant(session.connection(), session.info)


def get_db():
    with SessionLocal() as session:
        yield session
