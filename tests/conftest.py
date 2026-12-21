import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import auth
from app.main import create_app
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
    """REST client. The app uses the test's in-memory database."""
    app = create_app(session_factory=sessionmaker(engine, expire_on_commit=False), engine=engine)
    return TestClient(app)


@pytest.fixture()
def mcp_client(engine):
    """Client that also runs the app lifespan, which the MCP server needs."""
    app = create_app(session_factory=sessionmaker(engine, expire_on_commit=False), engine=engine)
    with TestClient(app) as c:
        yield c
