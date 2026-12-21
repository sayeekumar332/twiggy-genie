from sqlalchemy import func, select

from app.models import Dish, Restaurant


def test_seed_counts(session):
    assert session.scalar(select(func.count()).select_from(Restaurant)) == 120
    assert session.scalar(select(func.count()).select_from(Dish)) == 3000


def test_ids_are_kept_as_given(session):
    assert session.get(Restaurant, "R001").name == "Chaat Hub 1"
    assert session.get(Dish, "D0001").restaurant_id == "R001"


def test_nine_restaurants_are_closed(session):
    closed = session.scalars(select(Restaurant.id).where(Restaurant.is_open.is_(False))).all()
    assert len(closed) == 9


def test_allergen_masks_populated(session):
    with_allergen = session.scalar(select(func.count()).select_from(Dish).where(Dish.allergen_mask > 0))
    assert with_allergen > 0


def test_hosted_postgres_urls_get_the_psycopg_driver():
    from app.db import normalize_database_url as n

    assert n("postgresql://u:p@host/db?sslmode=require") == "postgresql+psycopg://u:p@host/db?sslmode=require"
    assert n("postgres://u:p@host/db") == "postgresql+psycopg://u:p@host/db"
    assert n("postgresql+psycopg://u:p@host/db") == "postgresql+psycopg://u:p@host/db"
    assert n("sqlite:///./twiggy.db") == "sqlite:///./twiggy.db"


def test_seed_respects_foreign_keys():
    """SQLite ignores foreign keys unless asked; Postgres never does. Seed with them enforced."""
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from app.models import Base
    from app.seed import seed

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(eng, "connect")
    def _fk_on(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(eng)
    with Session(eng) as s:
        assert seed(s) == (120, 3000)
