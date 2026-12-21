import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Base, User
from app.seed import seed


@pytest.fixture()
def session():
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        seed(s)
        yield s


@pytest.fixture()
def user(session):
    u = User(email="a@example.com", password_hash="x", city="Bengaluru", diet="veg")
    session.add(u)
    session.commit()
    return u
