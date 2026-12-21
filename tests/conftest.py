import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import auth
from app.db import get_db
from app.main import app
from app.models import Base, User
from app.seed import seed


@pytest.fixture()
def engine():
    # StaticPool: one in-memory database shared by every connection in the test
    eng = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        seed(s)
    return eng


@pytest.fixture()
def session(engine):
    with Session(engine) as s:
        yield s


@pytest.fixture()
def user(session):
    u = User(email="a@example.com", password_hash="x", city="Bengaluru", diet="veg")
    session.add(u)
    session.commit()
    return u


@pytest.fixture()
def make_user(session):
    def _make(diet="nonveg", allergens=(), city="Bengaluru", budget=None):
        u, _ = auth.create_eval_user(session, diet=diet, allergens=list(allergens), city=city, budget=budget)
        session.commit()
        return u
    return _make


@pytest.fixture()
def client(engine):
    def _db():
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_db] = _db
    yield TestClient(app)
    app.dependency_overrides.clear()
