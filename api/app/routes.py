import asyncio
import json
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from app.agent import get_state, run_genie_turn
from app.auth import bearer_tok, cur_usr
from app.db import SessionLocal, get_db
from app.guard import GuardErr
from app.models import ChatMsg, Usr
from app.schemas import CartAddIn, ChatIn, PlaceIn
from app.shop import (
    add_cart_item,
    cancel_ord,
    clear_cart,
    create_order,
    get_cart_view,
    get_order,
    get_rest_menu,
    list_orders,
    make_preview,
    search_rests,
    usual_order,
)

router = APIRouter(prefix="/api")


def raise_guard(e: GuardErr):
    code = 404 if e.code == "NOT_FOUND" else 400
    raise HTTPException(status_code=code, detail={"code": e.code, "message": e.msg})


@router.get("/restaurants")
def api_search(
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    veg: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    min_spice: int | None = None,
    max_eta: int | None = None,
    only_open: bool = False,
    usr: Usr = Depends(cur_usr),
    db: Session = Depends(get_db),
):
    return search_rests(
        db, usr, city, cuisine, query, veg, max_price, min_rating, min_spice, max_eta, only_open,
    )


@router.get("/restaurants/{rest_id}/menu")
def api_menu(
    rest_id: str,
    veg: bool = False,
    max_price: int | None = None,
    min_spice: int | None = None,
    query: str | None = None,
    usr: Usr = Depends(cur_usr),
    db: Session = Depends(get_db),
):
    try:
        return get_rest_menu(db, usr, rest_id, veg, max_price, min_spice, query=query)
    except GuardErr as e:
        raise_guard(e)


@router.get("/cart")
def api_cart(usr: Usr = Depends(cur_usr), db: Session = Depends(get_db)):
    return get_cart_view(db, usr)


@router.post("/cart/items")
def api_cart_add(body: CartAddIn, usr: Usr = Depends(cur_usr), db: Session = Depends(get_db)):
    try:
        return add_cart_item(db, usr, body.dish_id, body.qty, body.replace_cart)
    except GuardErr as e:
        raise_guard(e)


@router.delete("/cart")
def api_cart_clear(usr: Usr = Depends(cur_usr), db: Session = Depends(get_db)):
    return clear_cart(db, usr)


@router.post("/orders/preview")
def api_preview(usr: Usr = Depends(cur_usr), db: Session = Depends(get_db)):
    try:
        return make_preview(db, usr)
    except GuardErr as e:
        raise_guard(e)


@router.post("/orders")
def api_place(body: PlaceIn, usr: Usr = Depends(cur_usr), db: Session = Depends(get_db)):
    try:
        return create_order(db, usr, body.cfm_id, body.high_ok, body.over_ok)
    except GuardErr as e:
        raise_guard(e)


@router.get("/orders")
def api_orders(usr: Usr = Depends(cur_usr), db: Session = Depends(get_db)):
    return {"orders": list_orders(db, usr), "usual": usual_order(db, usr)}


@router.get("/orders/{ord_id}")
def api_order(ord_id: str, usr: Usr = Depends(cur_usr), db: Session = Depends(get_db)):
    try:
        return get_order(db, usr, ord_id)
    except GuardErr as e:
        raise_guard(e)


@router.post("/orders/{ord_id}/cancel")
def api_cancel(ord_id: str, usr: Usr = Depends(cur_usr), db: Session = Depends(get_db)):
    try:
        return cancel_ord(db, usr, ord_id)
    except GuardErr as e:
        raise_guard(e)


@router.get("/orders/{ord_id}/events")
async def api_order_events(ord_id: str, request: Request, usr: Usr = Depends(cur_usr)):
    async def stream():
        last_status = None
        for _ in range(30):
            if await request.is_disconnected():
                break
            db = SessionLocal()
            try:
                out = get_order(db, usr, ord_id)
            except GuardErr as e:
                yield f"event: error\ndata: {json.dumps({'code': e.code, 'message': e.msg})}\n\n"
                return
            finally:
                db.close()

            if out.status != last_status:
                last_status = out.status
                yield f"event: status\ndata: {out.model_dump_json()}\n\n"
            if out.status in ("DELIVERED", "CANCELLED"):
                return
            await asyncio.sleep(5)

        yield f"event: reconnect\ndata: {json.dumps({'order_id': ord_id})}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/chat/history")
def api_chat_history(usr: Usr = Depends(cur_usr), db: Session = Depends(get_db)):
    msgs = (
        db.query(ChatMsg)
        .filter(ChatMsg.usr_id == usr.id)
        .order_by(ChatMsg.created_at.asc())
        .limit(100)
        .all()
    )
    st = get_state(db, usr.id)
    return {
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "text": m.text,
                "meta": m.meta or {},
                "created_at": m.created_at.isoformat(),
            }
            for m in msgs
        ],
        "usual": usual_order(db, usr),
        "pending_cfm_id": st.pending_cfm_id,
    }


@router.delete("/chat/history")
def api_chat_reset(usr: Usr = Depends(cur_usr), db: Session = Depends(get_db)):
    db.query(ChatMsg).filter(ChatMsg.usr_id == usr.id).delete()
    st = get_state(db, usr.id)
    st.pending_cfm_id = None
    st.pending_high = False
    st.high_asked = False
    st.pending_over = False
    st.strict_diet = None
    st.extra_allergens = []
    st.max_budget = None
    db.commit()
    return {"ok": True}


@router.post("/chat")
async def api_chat(body: ChatIn, request: Request, usr: Usr = Depends(cur_usr)):
    tok = bearer_tok(request.headers.get("authorization"))
    base_url = str(request.base_url)

    async def stream():
        db = SessionLocal()
        try:
            u = db.query(Usr).filter(Usr.id == usr.id).first()
            async for ev in run_genie_turn(db, u, tok, body.message, base_url):
                yield f"event: {ev['event']}\ndata: {json.dumps(ev['data'])}\n\n"
        finally:
            db.close()

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
