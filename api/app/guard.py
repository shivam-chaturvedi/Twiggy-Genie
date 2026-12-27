import hashlib
import json
import math
import os
import re
from datetime import datetime, timedelta, timezone
from app.cfg import (
    DELIVERY_FEE,
    FREE_DELIVERY_MIN,
    GST_RATE,
    PLATFORM_FEE,
    SPEED_KMPH,
)

IST = timezone(timedelta(hours=5, minutes=30))

DIET_RANK = {
    "nonveg": 0,
    "eggetarian": 1,
    "veg": 2,
    "jain": 3,
}

ALLERGEN_MAP = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "moongfali": "peanut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "cheese": "dairy",
    "butter": "dairy",
    "ghee": "dairy",
    "cream": "dairy",
    "curd": "dairy",
    "yogurt": "dairy",
    "paneer": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "maida": "gluten",
    "barley": "gluten",
    "rye": "gluten",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
    "mussel": "shellfish",
    "oyster": "shellfish",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "tofu": "soy",
    "egg": "egg",
    "eggs": "egg",
    "anda": "egg",
    "tree_nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "nut": "tree_nut",
    "nuts": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "pistachio": "tree_nut",
    "hazelnut": "tree_nut",
    "pecan": "tree_nut",
}


class GuardErr(Exception):
    def __init__(self, code: str, msg: str):
        super().__init__(msg)
        self.code = code
        self.msg = msg


def clean_name(txt: str, limit: int = 80) -> str:
    if not txt:
        return ""
    out = re.sub(r"[\x00-\x1f\x7f]+", " ", str(txt))
    out = re.sub(r"\s+", " ", out).strip()
    return out[:limit]


def norm_allergen(val: str) -> str:
    key = re.sub(r"[\s\-]+", "_", str(val).strip().lower())
    return ALLERGEN_MAP.get(key, key)


def norm_allergens(vals: list[str] | None) -> list[str]:
    if not vals:
        return []
    seen = []
    for item in vals:
        n = norm_allergen(item)
        if n and n not in seen:
            seen.append(n)
    return seen


def allergen_hit(dish_allergens: list[str] | None, usr_allergens: list[str]) -> str | None:
    need = norm_allergens(usr_allergens)
    if not need:
        return None
    if dish_allergens is None:
        return "missing_info"
    have = set(norm_allergens(dish_allergens))
    for item in need:
        if item in have:
            return item
    return None


def diet_ok(veg_type: str, jain_ok: bool, diet: str) -> bool:
    vt = (veg_type or "").lower()
    d = (diet or "veg").lower()
    if d == "nonveg":
        return True
    if d == "eggetarian":
        return vt in ("veg", "egg")
    if d == "veg":
        return vt == "veg"
    if d == "jain":
        return vt == "veg" and bool(jain_ok)
    return False


def stricter_diet(base_diet: str, req_diet: str | None) -> str:
    if not req_diet:
        return base_diet
    b = base_diet.lower()
    r = req_diet.lower()
    if r not in DIET_RANK:
        return b
    if DIET_RANK[r] > DIET_RANK.get(b, 0):
        return r
    return b


def now_ist() -> datetime:
    raw = os.getenv("FIXED_NOW", "").strip()
    if raw:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        return dt.astimezone(IST)
    return datetime.now(IST)


def check_hours_on() -> bool:
    return os.getenv("CHECK_HOURS", "true").lower() == "true"


def parse_span(hours: str) -> tuple[int, int] | None:
    m = re.match(r"^\s*(\d{2}):(\d{2})-(\d{2}):(\d{2})\s*$", hours or "")
    if not m:
        return None
    sh, sm, eh, em = [int(x) for x in m.groups()]
    return sh * 60 + sm, eh * 60 + em


def is_in_hours(open_hours: str, dt_ist: datetime) -> bool:
    span = parse_span(open_hours)
    if span is None:
        return False
    start, end = span
    cur = dt_ist.hour * 60 + dt_ist.minute
    if start <= end:
        return start <= cur < end
    return cur >= start or cur < end


def next_open_label(open_hours: str, dt_ist: datetime) -> str | None:
    span = parse_span(open_hours)
    if span is None:
        return None
    start, _ = span
    sh, sm = divmod(start, 60)
    cur = dt_ist.hour * 60 + dt_ist.minute
    day = "today" if cur < start else "tomorrow"
    return f"{sh:02d}:{sm:02d} IST {day}"


def rest_open_status(is_open_flag: bool, open_hours: str, dt_ist: datetime | None = None) -> tuple[bool, str | None]:
    if not is_open_flag:
        return False, "closed today"
    if not check_hours_on():
        return True, None
    now = dt_ist or now_ist()
    if is_in_hours(open_hours, now):
        return True, None
    return False, next_open_label(open_hours, now)


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def calc_eta(prep_min: int, rlat: float, rlng: float, ulat: float, ulng: float) -> tuple[float, int]:
    dist = haversine_km(rlat, rlng, ulat, ulng)
    travel = math.ceil((dist / max(SPEED_KMPH, 1.0)) * 60)
    return round(dist, 2), int(prep_min + travel)


def calc_fees(subtotal: int) -> tuple[int, int, int, int]:
    dlv = 0 if subtotal > FREE_DELIVERY_MIN else DELIVERY_FEE
    plat = PLATFORM_FEE if subtotal > 0 else 0
    gst = int(round(subtotal * GST_RATE))
    tot = int(subtotal + dlv + plat + gst)
    return dlv, plat, gst, tot


def cart_hash(rest_id: str, lines: list[dict], dlv: int, plat: int, gst: int, tot: int) -> str:
    body = {
        "rest_id": rest_id,
        "lines": sorted(
            [{"dish_id": x["dish_id"], "qty": x["qty"], "price": x["price"]} for x in lines],
            key=lambda x: x["dish_id"],
        ),
        "dlv": dlv,
        "plat": plat,
        "gst": gst,
        "tot": tot,
    }
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def ord_status(placed_at: datetime, cancelled_at: datetime | None, now: datetime | None = None) -> str:
    if cancelled_at is not None:
        return "CANCELLED"
    cur = now or datetime.now(timezone.utc)
    if placed_at.tzinfo is None:
        placed_at = placed_at.replace(tzinfo=timezone.utc)
    mins = (cur.astimezone(timezone.utc) - placed_at.astimezone(timezone.utc)).total_seconds() / 60.0
    if mins < 1:
        return "PLACED"
    if mins < 3:
        return "ACCEPTED"
    if mins < 8:
        return "PREPARING"
    if mins < 15:
        return "OUT_FOR_DELIVERY"
    return "DELIVERED"
