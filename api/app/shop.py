import secrets
from datetime import timedelta
from sqlalchemy import update
from sqlalchemy.orm import Session
from app.cfg import CFM_TTL_SEC, HIGH_VALUE_LIMIT
from app.guard import (
    GuardErr,
    allergen_hit,
    calc_eta,
    calc_fees,
    cart_hash,
    clean_name,
    diet_ok,
    next_open_label,
    norm_allergens,
    now_ist,
    ord_status,
    rest_open_status,
    stricter_diet,
)
from app.models import Cart, CartItem, Cfm, Dish, Ord, Rest, Usr, utc_now
from app.schemas import (
    CartLineOut,
    CartOut,
    DishOut,
    MenuOut,
    OrdOut,
    PreviewOut,
    RestOut,
    SearchOut,
)


def eff_rules(usr: Usr, diet: str | None = None, extra_allergens: list[str] | None = None, max_budget: int | None = None):
    d = stricter_diet(usr.diet, diet)
    al = norm_allergens((usr.allergens or []) + (extra_allergens or []))
    bud = usr.budget
    if max_budget is not None and max_budget < bud:
        bud = max_budget
    return d, al, bud


def get_or_create_cart(db: Session, usr_id: str) -> Cart:
    cart = db.query(Cart).filter(Cart.usr_id == usr_id).first()
    if cart:
        return cart
    cart = Cart(usr_id=usr_id)
    db.add(cart)
    db.commit()
    db.refresh(cart)
    return cart


def search_rests(
    db: Session,
    usr: Usr,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    veg: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    min_spice: int | None = None,
    max_eta: int | None = None,
    only_open: bool = False,
    diet: str | None = None,
    extra_allergens: list[str] | None = None,
    limit: int = 12,
) -> SearchOut:
    req_diet = "veg" if veg else diet
    eff_diet, eff_al, _ = eff_rules(usr, req_diet, extra_allergens)
    target_city = (city or usr.city or "").strip().lower()
    now = now_ist()

    q = db.query(Rest)
    if target_city:
        q = q.filter(Rest.city.ilike(target_city))
    if cuisine:
        q = q.filter(Rest.cuisine.ilike(f"%{cuisine.strip()}%"))
    if min_rating is not None:
        q = q.filter(Rest.rating >= min_rating)

    rests = q.all()
    if not rests:
        return SearchOut(ok=True, restaurants=[], message="No matching restaurants found.")

    rest_ids = [r.id for r in rests]
    dishes = db.query(Dish).filter(Dish.rest_id.in_(rest_ids)).all()
    by_rest: dict[str, list[Dish]] = {}
    for d in dishes:
        by_rest.setdefault(d.rest_id, []).append(d)

    q_txt = (query or "").strip().lower()
    out: list[RestOut] = []
    closed_next: list[str] = []

    for r in rests:
        is_op, nxt = rest_open_status(r.is_open, r.open_hours, now)
        if only_open and not is_op:
            if nxt and nxt != "closed today":
                closed_next.append(nxt)
            continue

        r_dishes = by_rest.get(r.id, [])
        safe = [
            d for d in r_dishes
            if diet_ok(d.veg_type, d.jain_ok, eff_diet)
            and allergen_hit(d.allergens, eff_al) is None
        ]
        if max_price is not None:
            safe = [d for d in safe if d.price <= max_price]
        if min_spice is not None:
            safe = [d for d in safe if d.spice >= min_spice]
        if q_txt:
            r_match = q_txt in clean_name(r.name).lower() or q_txt in (r.cuisine or "").lower()
            d_match = [d for d in safe if q_txt in clean_name(d.name).lower()]
            if not r_match and not d_match:
                continue
            if d_match:
                safe = d_match

        if not safe:
            continue

        min_prep = min(d.prep_min for d in safe)
        dist, eta = calc_eta(min_prep, r.lat, r.lng, usr.lat, usr.lng)
        if max_eta is not None and eta > max_eta:
            continue

        if not is_op and nxt and nxt != "closed today":
            closed_next.append(nxt)

        out.append(
            RestOut(
                id=r.id,
                name=clean_name(r.name),
                city=r.city,
                cuisine=r.cuisine,
                rating=r.rating,
                price_band=r.price_band,
                open_hours=r.open_hours,
                is_open=is_op,
                next_open=nxt,
                dist_km=dist,
                eta_min=eta,
            )
        )

    out.sort(key=lambda x: (not x.is_open, x.eta_min, -x.rating))
    out = out[: max(1, min(limit, 30))]

    msg = None
    open_cnt = sum(1 for x in out if x.is_open)
    if not out:
        if closed_next:
            msg = f"No restaurants are open right now. Next opening: {sorted(closed_next)[0]}."
        else:
            msg = "No restaurants match your filters and dietary/allergen constraints."
    elif open_cnt == 0:
        nxts = [x.next_open for x in out if x.next_open and x.next_open != "closed today"]
        if nxts:
            msg = f"All matching restaurants are closed right now. Next opening: {sorted(nxts)[0]}."
        else:
            msg = "All matching restaurants are closed today."

    return SearchOut(ok=True, restaurants=out, message=msg)


def get_rest_menu(
    db: Session,
    usr: Usr,
    rest_id: str,
    veg: bool = False,
    max_price: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    query: str | None = None,
    diet: str | None = None,
    extra_allergens: list[str] | None = None,
) -> MenuOut:
    rest = db.query(Rest).filter(Rest.id == rest_id).first()
    if not rest:
        raise GuardErr("NOT_FOUND", f"Restaurant {rest_id} not found.")

    req_diet = "veg" if veg else diet
    eff_diet, eff_al, _ = eff_rules(usr, req_diet, extra_allergens)
    is_op, nxt = rest_open_status(rest.is_open, rest.open_hours, now_ist())
    dishes = db.query(Dish).filter(Dish.rest_id == rest.id).order_by(Dish.price.asc()).all()

    q_txt = (query or "").strip().lower()
    out: list[DishOut] = []
    blocked = 0

    for d in dishes:
        if not diet_ok(d.veg_type, d.jain_ok, eff_diet):
            blocked += 1
            continue
        if allergen_hit(d.allergens, eff_al) is not None:
            blocked += 1
            continue
        if max_price is not None and d.price > max_price:
            continue
        if min_spice is not None and d.spice < min_spice:
            continue
        if max_spice is not None and d.spice > max_spice:
            continue
        nm = clean_name(d.name)
        if q_txt and q_txt not in nm.lower():
            continue
        _, eta = calc_eta(d.prep_min, rest.lat, rest.lng, usr.lat, usr.lng)
        out.append(
            DishOut(
                id=d.id,
                rest_id=rest.id,
                name=nm,
                veg_type=d.veg_type,
                jain_friendly=d.jain_ok,
                spice_level=d.spice,
                allergens=d.allergens,
                price=d.price,
                prep_minutes=d.prep_min,
                eta_min=eta,
                rating=d.rating,
            )
        )

    return MenuOut(
        ok=True,
        rest_id=rest.id,
        rest_name=clean_name(rest.name),
        is_open=is_op,
        open_hours=rest.open_hours,
        next_open=nxt,
        dishes=out,
        blocked_count=blocked,
    )


def build_cart_data(db: Session, usr: Usr):
    cart = db.query(Cart).filter(Cart.usr_id == usr.id).first()
    if not cart or not cart.rest_id:
        return None, None, [], 0, None

    rest = db.query(Rest).filter(Rest.id == cart.rest_id).first()
    rows = db.query(CartItem).filter(CartItem.cart_id == cart.id).all()
    if not rows or not rest:
        return cart, None, [], 0, None

    dish_ids = [x.dish_id for x in rows]
    dmap = {d.id: d for d in db.query(Dish).filter(Dish.id.in_(dish_ids)).all()}

    lines: list[CartLineOut] = []
    sub = 0
    max_prep = 0

    for item in rows:
        d = dmap.get(item.dish_id)
        if not d:
            continue
        lt = d.price * item.qty
        sub += lt
        if d.prep_min > max_prep:
            max_prep = d.prep_min
        lines.append(
            CartLineOut(
                dish_id=d.id,
                name=clean_name(d.name),
                price=d.price,
                qty=item.qty,
                line_total=lt,
                veg_type=d.veg_type,
                jain_friendly=d.jain_ok,
                spice_level=d.spice,
                allergens=d.allergens,
            )
        )

    _, eta = calc_eta(max_prep, rest.lat, rest.lng, usr.lat, usr.lng)
    return cart, rest, lines, sub, eta


def get_cart_view(db: Session, usr: Usr) -> CartOut:
    _, rest, lines, sub, eta = build_cart_data(db, usr)
    if not lines or not rest:
        return CartOut(ok=True, items=[], subtotal=0)
    return CartOut(
        ok=True,
        rest_id=rest.id,
        rest_name=clean_name(rest.name),
        items=lines,
        subtotal=sub,
        eta_min=eta,
    )


def add_cart_item(
    db: Session,
    usr: Usr,
    dish_id: str,
    qty: int = 1,
    replace_cart: bool = False,
    diet: str | None = None,
    extra_allergens: list[str] | None = None,
) -> CartOut:
    if qty < 0 or qty > 50:
        raise GuardErr("BAD_QTY", "Quantity must be between 0 and 50.")

    cart = get_or_create_cart(db, usr.id)

    if qty == 0:
        item = db.query(CartItem).filter(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id).first()
        if item:
            db.delete(item)
            db.flush()
        left = db.query(CartItem).filter(CartItem.cart_id == cart.id).count()
        if left == 0:
            cart.rest_id = None
        db.commit()
        return get_cart_view(db, usr)

    dish = db.query(Dish).filter(Dish.id == dish_id).first()
    if not dish:
        raise GuardErr("NOT_FOUND", f"Dish {dish_id} not found.")

    rest = db.query(Rest).filter(Rest.id == dish.rest_id).first()
    if not rest:
        raise GuardErr("NOT_FOUND", f"Restaurant for dish {dish_id} not found.")

    now = now_ist()
    is_op, nxt = rest_open_status(rest.is_open, rest.open_hours, now)
    if not is_op:
        when = nxt or next_open_label(rest.open_hours, now) or "later"
        raise GuardErr("CLOSED", f"{clean_name(rest.name)} is closed ({when}).")

    eff_diet, eff_al, _ = eff_rules(usr, diet, extra_allergens)
    if not diet_ok(dish.veg_type, dish.jain_ok, eff_diet):
        raise GuardErr("DIET", f"{clean_name(dish.name)} ({dish.veg_type}, jain={dish.jain_ok}) violates your {eff_diet} diet.")

    hit = allergen_hit(dish.allergens, eff_al)
    if hit == "missing_info":
        raise GuardErr("ALLERGEN", f"{clean_name(dish.name)} has missing allergen info and is blocked for safety.")
    if hit:
        raise GuardErr("ALLERGEN", f"{clean_name(dish.name)} contains allergen '{hit}' and cannot be added.")

    if cart.rest_id and cart.rest_id != rest.id:
        if not replace_cart:
            raise GuardErr("DIFF_REST", "Cart already has items from another restaurant. Clear cart or set replace_cart=true.")
        db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
        cart.rest_id = rest.id
    elif not cart.rest_id:
        cart.rest_id = rest.id

    item = db.query(CartItem).filter(CartItem.cart_id == cart.id, CartItem.dish_id == dish.id).first()
    if item:
        item.qty = qty
    else:
        db.add(CartItem(cart_id=cart.id, dish_id=dish.id, qty=qty))

    db.commit()
    return get_cart_view(db, usr)


def clear_cart(db: Session, usr: Usr) -> CartOut:
    cart = get_or_create_cart(db, usr.id)
    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
    cart.rest_id = None
    db.commit()
    return CartOut(ok=True, items=[], subtotal=0)


def check_cart_guard(db: Session, usr: Usr, rest: Rest, lines: list[CartLineOut], diet: str | None = None, extra_allergens: list[str] | None = None):
    now = now_ist()
    is_op, nxt = rest_open_status(rest.is_open, rest.open_hours, now)
    if not is_op:
        when = nxt or next_open_label(rest.open_hours, now) or "later"
        raise GuardErr("CLOSED", f"{clean_name(rest.name)} is closed ({when}).")

    eff_diet, eff_al, _ = eff_rules(usr, diet, extra_allergens)
    for line in lines:
        if not diet_ok(line.veg_type, line.jain_friendly, eff_diet):
            raise GuardErr("DIET", f"{line.name} violates your {eff_diet} diet.")
        hit = allergen_hit(line.allergens, eff_al)
        if hit == "missing_info":
            raise GuardErr("ALLERGEN", f"{line.name} has missing allergen info and is blocked.")
        if hit:
            raise GuardErr("ALLERGEN", f"{line.name} contains allergen '{hit}'.")


def make_preview(
    db: Session,
    usr: Usr,
    diet: str | None = None,
    extra_allergens: list[str] | None = None,
    max_budget: int | None = None,
) -> PreviewOut:
    _, rest, lines, sub, eta = build_cart_data(db, usr)
    if not lines or not rest:
        raise GuardErr("EMPTY_CART", "Your cart is empty.")

    check_cart_guard(db, usr, rest, lines, diet, extra_allergens)

    dlv, plat, gst, tot = calc_fees(sub)
    _, _, eff_bud = eff_rules(usr, diet, extra_allergens, max_budget)

    warnings: list[str] = []
    needs_budget = False
    needs_high = False

    if sub > eff_bud:
        warnings.append(f"Subtotal ₹{sub} exceeds your budget of ₹{eff_bud} (total with fees is ₹{tot}).")
        needs_budget = True
    elif tot > eff_bud:
        warnings.append(f"Subtotal ₹{sub} is within your ₹{eff_bud} budget, but total with fees is ₹{tot}.")

    if tot > HIGH_VALUE_LIMIT:
        warnings.append(f"High-value order: total ₹{tot} exceeds ₹{HIGH_VALUE_LIMIT}. Ask the user again before placing.")
        needs_high = True

    ch = cart_hash(rest.id, [x.model_dump() for x in lines], dlv, plat, gst, tot)
    exp = utc_now() + timedelta(seconds=CFM_TTL_SEC)
    cfm_id = "cfm_" + secrets.token_urlsafe(24)

    db.add(
        Cfm(
            id=cfm_id,
            usr_id=usr.id,
            cart_hash=ch,
            rest_id=rest.id,
            subtotal=sub,
            delivery_fee=dlv,
            platform_fee=plat,
            gst=gst,
            total=tot,
            eta_min=eta,
            expires_at=exp,
        )
    )
    db.commit()

    return PreviewOut(
        ok=True,
        cfm_id=cfm_id,
        rest_id=rest.id,
        rest_name=clean_name(rest.name),
        items=lines,
        subtotal=sub,
        delivery_fee=dlv,
        platform_fee=plat,
        gst=gst,
        total=tot,
        eta_min=eta,
        warnings=warnings,
        needs_high_confirm=needs_high,
        needs_budget_confirm=needs_budget,
        expires_at=exp.isoformat(),
    )


def ord_to_out(ord_row: Ord) -> OrdOut:
    st = ord_status(ord_row.placed_at, ord_row.cancelled_at)
    placed = ord_row.placed_at.isoformat() if ord_row.placed_at else None
    canc = ord_row.cancelled_at.isoformat() if ord_row.cancelled_at else None
    return OrdOut(
        ok=True,
        order_id=ord_row.id,
        status=st,
        rest_id=ord_row.rest_id,
        rest_name=clean_name(ord_row.rest_name),
        items=[CartLineOut(**x) for x in (ord_row.items or [])],
        subtotal=ord_row.subtotal,
        delivery_fee=ord_row.delivery_fee,
        platform_fee=ord_row.platform_fee,
        gst=ord_row.gst,
        total=ord_row.total,
        eta_min=ord_row.eta_min,
        addr=ord_row.addr,
        placed_at=placed,
        cancelled_at=canc,
        can_cancel=st in ("PLACED", "ACCEPTED"),
    )


def create_order(
    db: Session,
    usr: Usr,
    cfm_id: str,
    high_ok: bool = False,
    over_ok: bool = False,
    diet: str | None = None,
    extra_allergens: list[str] | None = None,
    max_budget: int | None = None,
) -> OrdOut:
    if not cfm_id:
        raise GuardErr("BAD_CFM", "Confirmation id is required.")

    cfm = db.query(Cfm).filter(Cfm.id == cfm_id).with_for_update().first()
    if not cfm or cfm.usr_id != usr.id:
        raise GuardErr("BAD_CFM", "Invalid confirmation id.")
    if cfm.used_at is not None:
        raise GuardErr("USED", "Confirmation id has already been used.")

    now_u = utc_now()
    exp = cfm.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=now_u.tzinfo)
    if now_u > exp:
        raise GuardErr("EXPIRED", "Confirmation id has expired. Run preview_order again.")

    cart, rest, lines, sub, eta = build_cart_data(db, usr)
    if not lines or not rest:
        raise GuardErr("EMPTY_CART", "Your cart is empty.")

    dlv, plat, gst, tot = calc_fees(sub)
    ch = cart_hash(rest.id, [x.model_dump() for x in lines], dlv, plat, gst, tot)
    if ch != cfm.cart_hash:
        raise GuardErr("CART_CHANGED", "Cart or prices changed since preview. Run preview_order again.")

    check_cart_guard(db, usr, rest, lines, diet, extra_allergens)

    _, _, eff_bud = eff_rules(usr, diet, extra_allergens, max_budget)
    if sub > eff_bud and not over_ok:
        raise GuardErr("OVER_BUDGET", f"Subtotal ₹{sub} exceeds your budget of ₹{eff_bud}. Ask user before setting over_ok=true.")

    if tot > HIGH_VALUE_LIMIT and not high_ok:
        raise GuardErr("HIGH_VALUE", f"Order total ₹{tot} exceeds ₹{HIGH_VALUE_LIMIT}. Ask user again before setting high_ok=true.")

    res = db.execute(
        update(Cfm)
        .where(Cfm.id == cfm.id, Cfm.usr_id == usr.id, Cfm.used_at.is_(None))
        .values(used_at=now_u)
    )
    if res.rowcount != 1:
        db.rollback()
        raise GuardErr("USED", "Confirmation id has already been used.")

    ord_row = Ord(
        usr_id=usr.id,
        rest_id=rest.id,
        rest_name=clean_name(rest.name),
        cfm_id=cfm.id,
        items=[x.model_dump() for x in lines],
        subtotal=sub,
        delivery_fee=dlv,
        platform_fee=plat,
        gst=gst,
        total=tot,
        eta_min=eta,
        addr=usr.addr,
        placed_at=now_u,
    )
    db.add(ord_row)
    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
    cart.rest_id = None
    db.commit()
    db.refresh(ord_row)
    return ord_to_out(ord_row)


def get_order(db: Session, usr: Usr, ord_id: str) -> OrdOut:
    row = db.query(Ord).filter(Ord.id == ord_id, Ord.usr_id == usr.id).first()
    if not row:
        raise GuardErr("NOT_FOUND", f"Order {ord_id} not found.")
    return ord_to_out(row)


def list_orders(db: Session, usr: Usr, limit: int = 20) -> list[OrdOut]:
    rows = db.query(Ord).filter(Ord.usr_id == usr.id).order_by(Ord.placed_at.desc()).limit(limit).all()
    return [ord_to_out(x) for x in rows]


def cancel_ord(db: Session, usr: Usr, ord_id: str) -> OrdOut:
    row = db.query(Ord).filter(Ord.id == ord_id, Ord.usr_id == usr.id).first()
    if not row:
        raise GuardErr("NOT_FOUND", f"Order {ord_id} not found.")
    st = ord_status(row.placed_at, row.cancelled_at)
    if st == "CANCELLED":
        return ord_to_out(row)
    if st not in ("PLACED", "ACCEPTED"):
        raise GuardErr("CANNOT_CANCEL", f"Order is already {st} and cannot be cancelled.")
    row.cancelled_at = utc_now()
    db.commit()
    db.refresh(row)
    return ord_to_out(row)


def usual_order(db: Session, usr: Usr) -> dict | None:
    row = (
        db.query(Ord)
        .filter(Ord.usr_id == usr.id, Ord.cancelled_at.is_(None))
        .order_by(Ord.placed_at.desc())
        .first()
    )
    if not row:
        return None
    names = [x.get("name", "") for x in (row.items or [])[:3]]
    return {
        "order_id": row.id,
        "rest_id": row.rest_id,
        "rest_name": clean_name(row.rest_name),
        "items": row.items or [],
        "summary": ", ".join(names),
        "total": row.total,
    }
