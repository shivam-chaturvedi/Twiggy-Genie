import hashlib
import hmac
import secrets
from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session
from app.cfg import CITY_CENTERS
from app.db import SessionLocal, get_db
from app.guard import norm_allergens
from app.models import Usr
from app.schemas import (
    AuthOut,
    EvalTokIn,
    EvalTokOut,
    LoginIn,
    ProfileIn,
    ProfileOut,
    SignupIn,
)

router = APIRouter(prefix="/api")


def hash_pw(pw: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt.encode(), n=16384, r=8, p=1)
    return f"{salt}${dk.hex()}"


def verify_pw(pw: str, stored: str) -> bool:
    if "$" not in stored:
        return False
    salt, hx = stored.split("$", 1)
    dk = hashlib.scrypt(pw.encode(), salt=salt.encode(), n=16384, r=8, p=1)
    return hmac.compare_digest(dk.hex(), hx)


def hash_tok(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


def new_tok() -> tuple[str, str]:
    raw = "tg_" + secrets.token_urlsafe(32)
    return raw, hash_tok(raw)


def city_coords(city: str) -> tuple[float, float]:
    return CITY_CENTERS.get((city or "").strip().lower(), CITY_CENTERS["bengaluru"])


def prof_out(usr: Usr) -> ProfileOut:
    return ProfileOut(
        id=usr.id,
        email=usr.email,
        name=usr.name,
        addr=usr.addr,
        city=usr.city,
        lat=usr.lat,
        lng=usr.lng,
        diet=usr.diet,
        allergens=usr.allergens or [],
        budget=usr.budget,
    )


def usr_from_token(tok: str | None) -> Usr | None:
    if not tok:
        return None
    db = SessionLocal()
    try:
        return db.query(Usr).filter(Usr.tok_hash == hash_tok(tok)).first()
    finally:
        db.close()


def bearer_tok(auth: str | None) -> str | None:
    if not auth:
        return None
    parts = auth.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    tok = parts[1].strip()
    return tok or None


def cur_usr(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> Usr:
    tok = bearer_tok(authorization)
    if not tok:
        raise HTTPException(status_code=401, detail="missing bearer token")
    usr = db.query(Usr).filter(Usr.tok_hash == hash_tok(tok)).first()
    if not usr:
        raise HTTPException(status_code=401, detail="invalid token")
    return usr


@router.post("/auth/signup", response_model=AuthOut)
def signup(body: SignupIn, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if db.query(Usr).filter(Usr.email == email).first():
        raise HTTPException(status_code=409, detail="email already exists")
    lat, lng = city_coords(body.city)
    tok, th = new_tok()
    usr = Usr(
        email=email,
        pw_hash=hash_pw(body.password),
        tok_hash=th,
        name=body.name.strip() or "Guest",
        addr=body.addr.strip() or f"{body.city} Center",
        city=body.city.strip() or "Bengaluru",
        lat=body.lat if body.lat is not None else lat,
        lng=body.lng if body.lng is not None else lng,
        diet=body.diet,
        allergens=norm_allergens(body.allergens),
        budget=body.budget,
    )
    db.add(usr)
    db.commit()
    db.refresh(usr)
    return AuthOut(token=tok, profile=prof_out(usr))


@router.post("/auth/login", response_model=AuthOut)
def login(body: LoginIn, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    usr = db.query(Usr).filter(Usr.email == email).first()
    if not usr or not verify_pw(body.password, usr.pw_hash):
        raise HTTPException(status_code=401, detail="invalid email or password")
    tok, th = new_tok()
    usr.tok_hash = th
    db.commit()
    db.refresh(usr)
    return AuthOut(token=tok, profile=prof_out(usr))


@router.get("/profile", response_model=ProfileOut)
def get_profile(usr: Usr = Depends(cur_usr)):
    return prof_out(usr)


@router.put("/profile", response_model=ProfileOut)
def update_profile(body: ProfileIn, usr: Usr = Depends(cur_usr), db: Session = Depends(get_db)):
    row = db.query(Usr).filter(Usr.id == usr.id).first()
    if body.name is not None:
        row.name = body.name.strip() or row.name
    if body.addr is not None:
        row.addr = body.addr.strip() or row.addr
    if body.city is not None:
        row.city = body.city.strip() or row.city
        if body.lat is None and body.lng is None:
            row.lat, row.lng = city_coords(row.city)
    if body.lat is not None:
        row.lat = body.lat
    if body.lng is not None:
        row.lng = body.lng
    if body.diet is not None:
        row.diet = body.diet
    if body.allergens is not None:
        row.allergens = norm_allergens(body.allergens)
    if body.budget is not None:
        row.budget = body.budget
    db.commit()
    db.refresh(row)
    return prof_out(row)


@router.post("/eval/token", response_model=EvalTokOut)
def eval_token(body: EvalTokIn, db: Session = Depends(get_db)):
    lat, lng = city_coords(body.city)
    tok, th = new_tok()
    tag = secrets.token_hex(6)
    usr = Usr(
        email=f"eval_{tag}@twiggy.local",
        pw_hash=hash_pw(secrets.token_urlsafe(16)),
        tok_hash=th,
        name=f"Eval {tag}",
        addr=f"{body.city} Center",
        city=body.city.strip() or "Bengaluru",
        lat=lat,
        lng=lng,
        diet=body.diet,
        allergens=norm_allergens(body.allergens),
        budget=body.budget,
    )
    db.add(usr)
    db.commit()
    return EvalTokOut(token=tok)
