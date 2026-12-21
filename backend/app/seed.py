"""Load the Twiggy dataset into the database.

    python -m app.seed            # from backend/, seeds if the tables are empty
    python -m app.seed --reset    # drop everything and reseed
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import engine
from .guardrails import allergen_mask
from .models import Base, Dish, Restaurant

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def seed(session: Session, data_dir: Path = DATA_DIR) -> tuple[int, int]:
    restaurants = json.loads((data_dir / "restaurants.json").read_text())
    dishes = json.loads((data_dir / "dishes.json").read_text())

    # Postgres enforces the dishes -> restaurants foreign key, and the models declare no
    # relationship() for the ORM to order inserts by. So restaurants are flushed first.
    session.add_all(Restaurant(**r) for r in restaurants)
    session.flush()
    session.add_all(Dish(**d, allergen_mask=allergen_mask(d["allergens"])) for d in dishes)
    session.commit()
    return len(restaurants), len(dishes)


def main() -> None:
    reset = "--reset" in sys.argv
    if reset:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        if session.scalar(select(func.count()).select_from(Restaurant)):
            print("Already seeded. Use --reset to reload.")
            return
        r, d = seed(session)
        print(f"Seeded {r} restaurants and {d} dishes.")


if __name__ == "__main__":
    main()
