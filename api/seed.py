import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sqlalchemy.dialects.postgresql import insert as pg_insert
from app.cfg import DATA_DIR
from app.db import Base, SessionLocal, engine
from app.guard import norm_allergens
from app.models import Dish, Rest


def upsert_rows(db, model, rows: list[dict]):
    if not rows:
        return
    if db.bind.dialect.name == "postgresql":
        for i in range(0, len(rows), 500):
            chunk = rows[i : i + 500]
            stmt = pg_insert(model).values(chunk)
            upd = {
                k: getattr(stmt.excluded, k)
                for k in chunk[0].keys()
                if k != "id"
            }
            stmt = stmt.on_conflict_do_update(index_elements=["id"], set_=upd)
            db.execute(stmt)
        db.commit()
        return

    for row in rows:
        db.merge(model(**row))
    db.commit()


def run_seed():
    Base.metadata.create_all(bind=engine)
    rests = json.loads((DATA_DIR / "restaurants.json").read_text())
    dishes = json.loads((DATA_DIR / "dishes.json").read_text())

    rest_rows = [
        {
            "id": r["id"],
            "name": r["name"],
            "city": r["city"],
            "cuisine": r["cuisine"],
            "desc_raw": r.get("description", ""),
            "lat": float(r["lat"]),
            "lng": float(r["lng"]),
            "rating": float(r["rating"]),
            "open_hours": r["open_hours"],
            "is_open": bool(r["is_open"]),
            "price_band": int(r["price_band"]),
        }
        for r in rests
    ]

    dish_rows = [
        {
            "id": d["id"],
            "rest_id": d["restaurant_id"],
            "name": d["name"],
            "veg_type": d["veg_type"],
            "jain_ok": bool(d["jain_friendly"]),
            "spice": int(d["spice_level"]),
            "allergens": norm_allergens(d["allergens"]) if d.get("allergens") is not None else None,
            "price": int(d["price"]),
            "prep_min": int(d["prep_minutes"]),
            "rating": float(d["rating"]),
        }
        for d in dishes
    ]

    db = SessionLocal()
    try:
        upsert_rows(db, Rest, rest_rows)
        upsert_rows(db, Dish, dish_rows)
        print(f"seeded {len(rest_rows)} restaurants and {len(dish_rows)} dishes")
    finally:
        db.close()


if __name__ == "__main__":
    run_seed()
