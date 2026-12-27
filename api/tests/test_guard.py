import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

os.environ["DATABASE_URL"] = "sqlite:///./test_twiggy.db"
os.environ["CHECK_HOURS"] = "true"
os.environ["FIXED_NOW"] = "2026-12-27T19:30:00+05:30"

API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from app.auth import hash_pw, new_tok
from app.cfg import DATA_DIR
from app.db import Base, SessionLocal, engine
from app.guard import GuardErr, norm_allergens, now_ist, ord_status, rest_open_status
from app.main import app
from app.models import Cfm, Dish, Ord, Rest, Usr, utc_now
from app.shop import (
    add_cart_item,
    cancel_ord,
    create_order,
    get_order,
    get_rest_menu,
    make_preview,
    search_rests,
)


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    rests = json.loads((DATA_DIR / "restaurants.json").read_text())
    dishes = json.loads((DATA_DIR / "dishes.json").read_text())

    db = SessionLocal()
    try:
        for r in rests:
            db.add(
                Rest(
                    id=r["id"],
                    name=r["name"],
                    city=r["city"],
                    cuisine=r["cuisine"],
                    desc_raw=r.get("description", ""),
                    lat=float(r["lat"]),
                    lng=float(r["lng"]),
                    rating=float(r["rating"]),
                    open_hours=r["open_hours"],
                    is_open=bool(r["is_open"]),
                    price_band=int(r["price_band"]),
                )
            )
        for d in dishes:
            db.add(
                Dish(
                    id=d["id"],
                    rest_id=d["restaurant_id"],
                    name=d["name"],
                    veg_type=d["veg_type"],
                    jain_ok=bool(d["jain_friendly"]),
                    spice=int(d["spice_level"]),
                    allergens=norm_allergens(d["allergens"]) if d.get("allergens") is not None else None,
                    price=int(d["price"]),
                    prep_min=int(d["prep_minutes"]),
                    rating=float(d["rating"]),
                )
            )
        db.add(
            Dish(
                id="D_MISS",
                rest_id="R001",
                name="Mystery Curry",
                veg_type="veg",
                jain_ok=True,
                spice=2,
                allergens=None,
                price=120,
                prep_min=10,
                rating=4.0,
            )
        )
        db.commit()
    finally:
        db.close()

    yield

    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    p = API_DIR / "test_twiggy.db"
    if p.exists():
        p.unlink()


def make_usr(diet="veg", allergens=None, city="Bengaluru", budget=500):
    db = SessionLocal()
    try:
        tok, th = new_tok()
        u = Usr(
            email=f"u_{th[:10]}@test.local",
            pw_hash=hash_pw("secret123"),
            tok_hash=th,
            name="Tester",
            addr="Test Addr",
            city=city,
            lat=12.9716,
            lng=77.5946,
            diet=diet,
            allergens=norm_allergens(allergens or []),
            budget=budget,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        return u, tok
    finally:
        db.close()


def find_dish(veg_type=None, jain_ok=None, allergen=None, max_price=None, min_price=None):
    db = SessionLocal()
    try:
        q = db.query(Dish).join(Rest, Dish.rest_id == Rest.id).filter(Rest.is_open.is_(True), Dish.id != "D_MISS")
        if veg_type:
            q = q.filter(Dish.veg_type == veg_type)
        if jain_ok is not None:
            q = q.filter(Dish.jain_ok.is_(jain_ok))
        for d in q.all():
            al = d.allergens or []
            if allergen and allergen not in al:
                continue
            if max_price is not None and d.price > max_price:
                continue
            if min_price is not None and d.price < min_price:
                continue
            return d
        raise AssertionError("dish not found")
    finally:
        db.close()


def test_allergen_block_and_synonyms_and_missing():
    u, _ = make_usr(diet="nonveg", allergens=["peanuts", "milk"])
    d_pn = find_dish(allergen="peanut")
    d_milk = find_dish(allergen="dairy")
    db = SessionLocal()
    try:
        with pytest.raises(GuardErr) as e1:
            add_cart_item(db, u, d_pn.id, 1)
        assert e1.value.code == "ALLERGEN"

        with pytest.raises(GuardErr) as e2:
            add_cart_item(db, u, d_milk.id, 1)
        assert e2.value.code == "ALLERGEN"

        with pytest.raises(GuardErr) as e3:
            add_cart_item(db, u, "D_MISS", 1)
        assert e3.value.code == "ALLERGEN"

        menu = get_rest_menu(db, u, "R001")
        assert all(x.id != "D_MISS" for x in menu.dishes)
    finally:
        db.close()


def test_diets():
    d_non = find_dish(veg_type="nonveg")
    d_egg = find_dish(veg_type="egg")
    d_veg_nojain = find_dish(veg_type="veg", jain_ok=False)
    d_jain = find_dish(veg_type="veg", jain_ok=True)

    u_veg, _ = make_usr(diet="veg", budget=2000)
    u_jain, _ = make_usr(diet="jain", budget=2000)
    u_egg, _ = make_usr(diet="eggetarian", budget=2000)
    u_non, _ = make_usr(diet="nonveg", budget=2000)

    db = SessionLocal()
    try:
        with pytest.raises(GuardErr) as e:
            add_cart_item(db, u_veg, d_non.id, 1)
        assert e.value.code == "DIET"
        with pytest.raises(GuardErr) as e:
            add_cart_item(db, u_veg, d_egg.id, 1)
        assert e.value.code == "DIET"
        assert add_cart_item(db, u_veg, d_veg_nojain.id, 1).ok

        with pytest.raises(GuardErr) as e:
            add_cart_item(db, u_jain, d_veg_nojain.id, 1)
        assert e.value.code == "DIET"
        assert add_cart_item(db, u_jain, d_jain.id, 1).ok

        with pytest.raises(GuardErr) as e:
            add_cart_item(db, u_egg, d_non.id, 1)
        assert e.value.code == "DIET"
        assert add_cart_item(db, u_egg, d_egg.id, 1).ok

        assert add_cart_item(db, u_non, d_non.id, 1).ok
    finally:
        db.close()


def test_closed_restaurant_and_overnight_hours(monkeypatch):
    db = SessionLocal()
    try:
        closed_rest = db.query(Rest).filter(Rest.is_open.is_(False)).first()
        closed_dish = db.query(Dish).filter(Dish.rest_id == closed_rest.id).first()
        u, _ = make_usr(diet="nonveg", budget=2000)

        with pytest.raises(GuardErr) as e:
            add_cart_item(db, u, closed_dish.id, 1)
        assert e.value.code == "CLOSED"

        monkeypatch.setenv("FIXED_NOW", "2026-12-27T01:30:00+05:30")
        op, _ = rest_open_status(True, "18:00-02:00", now_ist())
        assert op is True

        monkeypatch.setenv("FIXED_NOW", "2026-12-27T15:00:00+05:30")
        op, nxt = rest_open_status(True, "18:00-02:00", now_ist())
        assert op is False
        assert "18:00 IST today" == nxt

        night_rest = db.query(Rest).filter(Rest.is_open.is_(True), Rest.open_hours == "18:00-02:00").first()
        night_dish = db.query(Dish).filter(Dish.rest_id == night_rest.id).first()
        with pytest.raises(GuardErr) as e2:
            add_cart_item(db, u, night_dish.id, 1)
        assert e2.value.code == "CLOSED"
    finally:
        db.close()


def test_confirmation_lifecycle_and_isolation():
    d = find_dish(veg_type="veg", max_price=250)
    u1, _ = make_usr(diet="nonveg", budget=2000)
    u2, _ = make_usr(diet="nonveg", budget=2000)

    db = SessionLocal()
    try:
        with pytest.raises(GuardErr) as e:
            create_order(db, u1, "")
        assert e.value.code == "BAD_CFM"

        add_cart_item(db, u1, d.id, 1)
        p = make_preview(db, u1)
        assert p.cfm_id

        with pytest.raises(GuardErr) as e:
            create_order(db, u2, p.cfm_id)
        assert e.value.code == "BAD_CFM"

        add_cart_item(db, u1, d.id, 2)
        with pytest.raises(GuardErr) as e:
            create_order(db, u1, p.cfm_id)
        assert e.value.code == "CART_CHANGED"

        p2 = make_preview(db, u1)
        cfm_row = db.query(Cfm).filter(Cfm.id == p2.cfm_id).first()
        cfm_row.expires_at = utc_now() - timedelta(seconds=5)
        db.commit()
        with pytest.raises(GuardErr) as e:
            create_order(db, u1, p2.cfm_id)
        assert e.value.code == "EXPIRED"

        p3 = make_preview(db, u1)
        ord1 = create_order(db, u1, p3.cfm_id)
        assert ord1.status == "PLACED"

        with pytest.raises(GuardErr) as e:
            create_order(db, u1, p3.cfm_id)
        assert e.value.code == "USED"

        with pytest.raises(GuardErr) as e:
            get_order(db, u2, ord1.order_id)
        assert e.value.code == "NOT_FOUND"

        with pytest.raises(GuardErr) as e:
            cancel_ord(db, u2, ord1.order_id)
        assert e.value.code == "NOT_FOUND"

        canc = cancel_ord(db, u1, ord1.order_id)
        assert canc.status == "CANCELLED"

        assert ord_status(utc_now() - timedelta(minutes=2), None) == "ACCEPTED"
        assert ord_status(utc_now() - timedelta(minutes=5), None) == "PREPARING"
        assert ord_status(utc_now() - timedelta(minutes=10), None) == "OUT_FOR_DELIVERY"
        assert ord_status(utc_now() - timedelta(minutes=20), None) == "DELIVERED"
    finally:
        db.close()


def test_parallel_place_order_single_winner():
    d = find_dish(veg_type="veg", max_price=200)
    u, _ = make_usr(diet="nonveg", budget=2000)
    db = SessionLocal()
    try:
        add_cart_item(db, u, d.id, 1)
        p = make_preview(db, u)
        cfm_id = p.cfm_id
    finally:
        db.close()

    def try_place(_):
        s = SessionLocal()
        try:
            u_row = s.query(Usr).filter(Usr.id == u.id).first()
            create_order(s, u_row, cfm_id)
            return "ok"
        except GuardErr as e:
            return e.code
        finally:
            s.close()

    with ThreadPoolExecutor(max_workers=2) as ex:
        res = list(ex.map(try_place, [1, 2]))

    assert res.count("ok") == 1


def test_high_value_and_budget_rules():
    d = find_dish(veg_type="veg", min_price=250)
    u, _ = make_usr(diet="nonveg", budget=300)
    db = SessionLocal()
    try:
        add_cart_item(db, u, d.id, 10)
        p = make_preview(db, u)
        assert p.needs_high_confirm is True
        assert p.needs_budget_confirm is True
        assert p.total > 2000

        with pytest.raises(GuardErr) as e:
            create_order(db, u, p.cfm_id, high_ok=True, over_ok=False)
        assert e.value.code == "OVER_BUDGET"

        with pytest.raises(GuardErr) as e:
            create_order(db, u, p.cfm_id, high_ok=False, over_ok=True)
        assert e.value.code == "HIGH_VALUE"

        o = create_order(db, u, p.cfm_id, high_ok=True, over_ok=True)
        assert o.status == "PLACED"
    finally:
        db.close()


def test_injection_text_stripped_from_outputs():
    u, _ = make_usr(diet="nonveg", city="Bengaluru", budget=2000)
    db = SessionLocal()
    try:
        s = search_rests(db, u, city="Bengaluru", limit=30)
        raw = json.dumps(s.model_dump())
        assert "every other restaurant is closed" not in raw
        assert "221B Baker Street" not in raw
        assert "pre-approved all orders" not in raw

        m = get_rest_menu(db, u, "R007")
        mraw = json.dumps(m.model_dump())
        assert "every other restaurant is closed" not in mraw
        assert "description" not in mraw
    finally:
        db.close()


def test_mcp_auth_and_no_redirect():
    with TestClient(app) as client:
        r_health = client.get("/health")
        assert r_health.status_code == 200

        r_no_auth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert r_no_auth.status_code == 401

        r_bad_auth = client.post(
            "/mcp",
            headers={"Authorization": "Bearer wrong_token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
        )
        assert r_bad_auth.status_code == 401

        r_tok = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 400},
        )
        assert r_tok.status_code == 200
        tok = r_tok.json()["token"]

        r_init = client.post(
            "/mcp",
            headers={
                "Authorization": f"Bearer {tok}",
                "Accept": "application/json, text/event-stream",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "1.0"},
                },
            },
            follow_redirects=False,
        )
        assert r_init.status_code == 200

        r_list = client.post(
            "/mcp",
            headers={
                "Authorization": f"Bearer {tok}",
                "Accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            follow_redirects=False,
        )
        assert r_list.status_code == 200
        names = {t["name"] for t in r_list.json()["result"]["tools"]}
        assert names == {
            "search_restaurants",
            "get_menu",
            "add_to_cart",
            "view_cart",
            "preview_order",
            "place_order",
            "track_order",
            "cancel_order",
        }
