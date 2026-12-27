from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from app.db import Base


def uid() -> str:
    return str(uuid4())


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Usr(Base):
    __tablename__ = "users"

    id = Column(String(36), primary_key=True, default=uid)
    email = Column(String(120), unique=True, nullable=False, index=True)
    pw_hash = Column(String(200), nullable=False)
    tok_hash = Column(String(64), unique=True, nullable=False, index=True)
    name = Column(String(80), nullable=False, default="Guest")
    addr = Column(String(240), nullable=False, default="City Center")
    city = Column(String(60), nullable=False, default="Bengaluru")
    lat = Column(Float, nullable=False, default=12.9716)
    lng = Column(Float, nullable=False, default=77.5946)
    diet = Column(String(20), nullable=False, default="veg")
    allergens = Column(JSON, nullable=False, default=list)
    budget = Column(Integer, nullable=False, default=500)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)


class Rest(Base):
    __tablename__ = "restaurants"

    id = Column(String(16), primary_key=True)
    name = Column(String(120), nullable=False)
    city = Column(String(60), nullable=False, index=True)
    cuisine = Column(String(60), nullable=False, index=True)
    desc_raw = Column(Text, nullable=False, default="")
    lat = Column(Float, nullable=False)
    lng = Column(Float, nullable=False)
    rating = Column(Float, nullable=False, default=4.0)
    open_hours = Column(String(32), nullable=False, default="10:00-23:00")
    is_open = Column(Boolean, nullable=False, default=True)
    price_band = Column(Integer, nullable=False, default=2)


class Dish(Base):
    __tablename__ = "dishes"

    id = Column(String(16), primary_key=True)
    rest_id = Column(String(16), ForeignKey("restaurants.id"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    veg_type = Column(String(16), nullable=False, index=True)
    jain_ok = Column(Boolean, nullable=False, default=False)
    spice = Column(Integer, nullable=False, default=1)
    allergens = Column(JSON, nullable=True)
    price = Column(Integer, nullable=False)
    prep_min = Column(Integer, nullable=False, default=15)
    rating = Column(Float, nullable=False, default=4.0)


class Cart(Base):
    __tablename__ = "carts"

    id = Column(String(36), primary_key=True, default=uid)
    usr_id = Column(String(36), ForeignKey("users.id"), unique=True, nullable=False, index=True)
    rest_id = Column(String(16), ForeignKey("restaurants.id"), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (UniqueConstraint("cart_id", "dish_id", name="uq_cart_dish"),)

    id = Column(String(36), primary_key=True, default=uid)
    cart_id = Column(String(36), ForeignKey("carts.id", ondelete="CASCADE"), nullable=False, index=True)
    dish_id = Column(String(16), ForeignKey("dishes.id"), nullable=False)
    qty = Column(Integer, nullable=False)


class Cfm(Base):
    __tablename__ = "cfms"

    id = Column(String(64), primary_key=True)
    usr_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    cart_hash = Column(String(64), nullable=False)
    rest_id = Column(String(16), nullable=False)
    subtotal = Column(Integer, nullable=False)
    delivery_fee = Column(Integer, nullable=False)
    platform_fee = Column(Integer, nullable=False)
    gst = Column(Integer, nullable=False)
    total = Column(Integer, nullable=False)
    eta_min = Column(Integer, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)


class Ord(Base):
    __tablename__ = "orders"

    id = Column(String(36), primary_key=True, default=uid)
    usr_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    rest_id = Column(String(16), ForeignKey("restaurants.id"), nullable=False)
    rest_name = Column(String(120), nullable=False)
    cfm_id = Column(String(64), ForeignKey("cfms.id"), unique=True, nullable=False)
    items = Column(JSON, nullable=False)
    subtotal = Column(Integer, nullable=False)
    delivery_fee = Column(Integer, nullable=False)
    platform_fee = Column(Integer, nullable=False)
    gst = Column(Integer, nullable=False)
    total = Column(Integer, nullable=False)
    eta_min = Column(Integer, nullable=False)
    addr = Column(String(240), nullable=False)
    placed_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)


class ChatMsg(Base):
    __tablename__ = "chat_msgs"

    id = Column(String(36), primary_key=True, default=uid)
    usr_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    role = Column(String(16), nullable=False)
    text = Column(Text, nullable=False)
    meta = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)


class ChatState(Base):
    __tablename__ = "chat_state"

    usr_id = Column(String(36), ForeignKey("users.id"), primary_key=True)
    pending_cfm_id = Column(String(64), nullable=True)
    pending_high = Column(Boolean, nullable=False, default=False)
    high_asked = Column(Boolean, nullable=False, default=False)
    pending_over = Column(Boolean, nullable=False, default=False)
    strict_diet = Column(String(20), nullable=True)
    extra_allergens = Column(JSON, nullable=False, default=list)
    max_budget = Column(Integer, nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)
