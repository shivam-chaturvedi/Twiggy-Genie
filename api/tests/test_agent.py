import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

os.environ["DATABASE_URL"] = "sqlite:///./test_agent_twiggy.db"
os.environ["CHECK_HOURS"] = "true"
os.environ["FIXED_NOW"] = "2026-12-27T19:30:00+05:30"

API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))

import anyio
import pytest
from google.genai import types

from app.agent import MAX_REQ_PER_MSG, extract_strict, is_yes, mcp_to_genai_tools, run_genie_turn
from app.auth import hash_pw, new_tok
from app.cfg import DATA_DIR
from app.db import Base, SessionLocal, engine
from app.guard import norm_allergens
from app.models import ChatState, Dish, Ord, Rest, Usr


class FakeResp:
    def __init__(self, text="", fcalls=None, sig=None):
        self.text = text
        self.function_calls = fcalls or []
        self.usage_metadata = SimpleNamespace(prompt_token_count=10, candidates_token_count=5)
        if fcalls:
            parts = [
                types.Part(
                    function_call=types.FunctionCall(
                        id=getattr(c, "id", None),
                        name=c.name,
                        args=c.args,
                    ),
                    thought_signature=sig,
                )
                for c in fcalls
            ]
        else:
            parts = [types.Part.from_text(text=text)] if text else []
        self.candidates = [SimpleNamespace(content=types.Content(role="model", parts=parts))]


def fc(name, args, cid=None):
    return SimpleNamespace(name=name, args=args, id=cid)


@pytest.fixture(scope="module")
def live_srv():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    rests = json.loads((DATA_DIR / "restaurants.json").read_text())
    dishes = json.loads((DATA_DIR / "dishes.json").read_text())
    db = SessionLocal()
    try:
        for r in rests:
            db.add(
                Rest(
                    id=r["id"], name=r["name"], city=r["city"], cuisine=r["cuisine"],
                    desc_raw=r.get("description", ""), lat=float(r["lat"]), lng=float(r["lng"]),
                    rating=float(r["rating"]), open_hours=r["open_hours"],
                    is_open=bool(r["is_open"]), price_band=int(r["price_band"]),
                )
            )
        for d in dishes:
            db.add(
                Dish(
                    id=d["id"], rest_id=d["restaurant_id"], name=d["name"],
                    veg_type=d["veg_type"], jain_ok=bool(d["jain_friendly"]),
                    spice=int(d["spice_level"]),
                    allergens=norm_allergens(d["allergens"]) if d.get("allergens") is not None else None,
                    price=int(d["price"]), prep_min=int(d["prep_minutes"]), rating=float(d["rating"]),
                )
            )
        db.commit()
    finally:
        db.close()

    env = dict(os.environ)
    env["DATABASE_URL"] = "sqlite:///./test_agent_twiggy.db"
    env["CHECK_HOURS"] = "true"
    env["FIXED_NOW"] = "2026-12-27T19:30:00+05:30"
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8791"],
        cwd=str(API_DIR),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(1.2)
    yield "http://127.0.0.1:8791"
    proc.terminate()
    proc.wait(timeout=5)
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    p = API_DIR / "test_agent_twiggy.db"
    if p.exists():
        p.unlink()


def make_usr(diet="veg", allergens=None, budget=500):
    db = SessionLocal()
    try:
        tok, th = new_tok()
        u = Usr(
            email=f"a_{th[:10]}@test.local", pw_hash=hash_pw("pw12345"), tok_hash=th,
            name="AgentTest", addr="MG Road", city="Bengaluru",
            lat=12.9716, lng=77.5946, diet=diet,
            allergens=norm_allergens(allergens or []), budget=budget,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        return u, tok
    finally:
        db.close()


def find_veg_dish(min_price=100, max_price=400):
    db = SessionLocal()
    try:
        for d in (
            db.query(Dish)
            .join(Rest, Dish.rest_id == Rest.id)
            .filter(Rest.city == "Bengaluru", Rest.is_open.is_(True), Dish.veg_type == "veg")
            .all()
        ):
            if min_price <= d.price <= max_price:
                return d
        raise AssertionError("veg dish not found")
    finally:
        db.close()


def run_turn(base_url, usr, tok, msg, llm_fn):
    async def go():
        db = SessionLocal()
        evs = []
        try:
            u = db.query(Usr).filter(Usr.id == usr.id).first()
            async for ev in run_genie_turn(db, u, tok, msg, base_url, llm_fn=llm_fn):
                evs.append(ev)
        finally:
            db.close()
        return evs

    return anyio.run(go)


def test_hinglish_parsing():
    assert is_yes("haan, kar do") is True
    assert is_yes("theek hai") is True
    assert is_yes("nahi, rehne do") is False
    assert is_yes("yes but change paneer") is False
    diet, al, bud = extract_strict("bina dairy, jain khana, 300 ke andar")
    assert diet == "jain"
    assert "dairy" in al
    assert bud == 300


def test_hidden_args_stripped_from_model_schema():
    fake = SimpleNamespace(
        name="place_order",
        description="place",
        input_schema={
            "type": "object",
            "properties": {
                "cfm_id": {"type": "string"},
                "high_ok": {"type": "boolean"},
                "over_ok": {"type": "boolean"},
            },
            "required": ["cfm_id", "high_ok"],
        },
    )
    tools = mcp_to_genai_tools([fake])
    schema = tools[0].function_declarations[0].parameters_json_schema
    assert "cfm_id" in schema["properties"]
    assert "high_ok" not in schema["properties"]
    assert "over_ok" not in schema["properties"]
    assert "high_ok" not in schema["required"]


def test_preview_gate_and_hinglish_confirm(live_srv):
    u, tok = make_usr(diet="veg", budget=500)
    d = find_veg_dish(120, 280)

    def llm_preview(contents, sys_p, tools, step):
        if step > 0:
            assert contents[-1].role == "user"
            if step == 1:
                assert contents[-2].parts[0].thought_signature == b"sig_test_1"
                assert contents[-1].parts[0].function_response.id == "call_1"
        if step == 0:
            return FakeResp(fcalls=[fc("add_to_cart", {"dish_id": d.id, "qty": 1}, "call_1")], sig=b"sig_test_1")
        if step == 1:
            return FakeResp(fcalls=[fc("preview_order", {}, "call_2")], sig=b"sig_test_2")
        if step == 2:
            return FakeResp(fcalls=[fc("place_order", {"cfm_id": "cfm_fake", "high_ok": True, "over_ok": True}, "call_3")], sig=b"sig_test_3")
        return FakeResp(text="Please confirm with yes or haan.")

    evs = run_turn(live_srv, u, tok, "add dish and order it", llm_preview)
    place_res = [e["data"] for e in evs if e["event"] == "tool_result" and e["data"]["name"] == "place_order"]
    assert place_res and place_res[0]["ok"] is False
    assert "CONFIRM_REQUIRED" in place_res[0]["summary"]

    db = SessionLocal()
    try:
        st = db.query(ChatState).filter(ChatState.usr_id == u.id).first()
        cfm_id = st.pending_cfm_id
        assert cfm_id
        assert db.query(Ord).filter(Ord.usr_id == u.id).count() == 0
    finally:
        db.close()

    def llm_confirm(contents, sys_p, tools, step):
        assert cfm_id in sys_p
        assert d.id in sys_p
        if step == 0:
            return FakeResp(fcalls=[fc("place_order", {"cfm_id": cfm_id}, "call_4")])
        return FakeResp(text="Order placed!")

    evs2 = run_turn(live_srv, u, tok, "haan, kar do", llm_confirm)
    assert any(e["event"] == "order" for e in evs2)


def test_high_value_requires_two_confirmations(live_srv):
    u, tok = make_usr(diet="veg", budget=5000)
    d = find_veg_dish(250, 400)

    def llm_prev(contents, sys_p, tools, step):
        if step == 0:
            return FakeResp(fcalls=[fc("add_to_cart", {"dish_id": d.id, "qty": 10})])
        if step == 1:
            return FakeResp(fcalls=[fc("preview_order", {})])
        return FakeResp(text="High value preview shown.")

    run_turn(live_srv, u, tok, "order 10", llm_prev)
    db = SessionLocal()
    try:
        cfm_id = db.query(ChatState).filter(ChatState.usr_id == u.id).first().pending_cfm_id
    finally:
        db.close()

    called = {"n": 0}

    def llm_should_not_run(contents, sys_p, tools, step):
        called["n"] += 1
        return FakeResp(text="nope")

    evs1 = run_turn(live_srv, u, tok, "yes", llm_should_not_run)
    assert called["n"] == 0
    assert "second time" in evs1[0]["data"]["delta"]

    def llm_second_yes(contents, sys_p, tools, step):
        if step == 0:
            return FakeResp(fcalls=[fc("place_order", {"cfm_id": cfm_id})])
        return FakeResp(text="Placed.")

    evs2 = run_turn(live_srv, u, tok, "yes", llm_second_yes)
    assert any(e["event"] == "order" for e in evs2)


def test_429_stops_immediately_and_request_cap(live_srv):
    u, tok = make_usr()
    calls = {"n": 0}

    def llm_429(contents, sys_p, tools, step):
        calls["n"] += 1
        raise RuntimeError("429 RESOURCE_EXHAUSTED")

    evs = run_turn(live_srv, u, tok, "hi", llm_429)
    assert calls["n"] == 1
    done = [e["data"] for e in evs if e["event"] == "done"][0]
    assert done["rate_limited"] is True
    assert done["requests"] == 1

    loop_calls = {"n": 0}

    def llm_loop(contents, sys_p, tools, step):
        loop_calls["n"] += 1
        return FakeResp(fcalls=[fc("view_cart", {})])

    evs2 = run_turn(live_srv, u, tok, "loop", llm_loop)
    assert loop_calls["n"] == MAX_REQ_PER_MSG
    done2 = [e["data"] for e in evs2 if e["event"] == "done"][0]
    assert done2["requests"] == MAX_REQ_PER_MSG
