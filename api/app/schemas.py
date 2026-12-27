from typing import Literal
from pydantic import BaseModel, Field

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]


class ErrOut(BaseModel):
    code: str
    message: str


class SignupIn(BaseModel):
    email: str = Field(min_length=3, max_length=120)
    password: str = Field(min_length=6, max_length=128)
    name: str = Field(default="Guest", max_length=80)
    addr: str = Field(default="City Center", max_length=240)
    city: str = Field(default="Bengaluru", max_length=60)
    lat: float | None = None
    lng: float | None = None
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list)
    budget: int = Field(default=500, ge=50, le=50000)


class LoginIn(BaseModel):
    email: str
    password: str


class ProfileIn(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    addr: str | None = Field(default=None, max_length=240)
    city: str | None = Field(default=None, max_length=60)
    lat: float | None = None
    lng: float | None = None
    diet: Diet | None = None
    allergens: list[str] | None = None
    budget: int | None = Field(default=None, ge=50, le=50000)


class ProfileOut(BaseModel):
    id: str
    email: str
    name: str
    addr: str
    city: str
    lat: float
    lng: float
    diet: Diet
    allergens: list[str]
    budget: int


class AuthOut(BaseModel):
    token: str
    profile: ProfileOut


class EvalTokIn(BaseModel):
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: int = Field(default=500, ge=1, le=50000)


class EvalTokOut(BaseModel):
    token: str


class RestOut(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    open_hours: str
    is_open: bool
    next_open: str | None = None
    dist_km: float
    eta_min: int


class SearchOut(BaseModel):
    ok: bool = True
    restaurants: list[RestOut] = Field(default_factory=list)
    message: str | None = None
    error: ErrOut | None = None


class DishOut(BaseModel):
    id: str
    rest_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None
    price: int
    prep_minutes: int
    eta_min: int
    rating: float


class MenuOut(BaseModel):
    ok: bool = True
    rest_id: str | None = None
    rest_name: str | None = None
    is_open: bool | None = None
    open_hours: str | None = None
    next_open: str | None = None
    dishes: list[DishOut] = Field(default_factory=list)
    blocked_count: int = 0
    error: ErrOut | None = None


class CartLineOut(BaseModel):
    dish_id: str
    name: str
    price: int
    qty: int
    line_total: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None


class CartOut(BaseModel):
    ok: bool = True
    rest_id: str | None = None
    rest_name: str | None = None
    items: list[CartLineOut] = Field(default_factory=list)
    subtotal: int = 0
    eta_min: int | None = None
    error: ErrOut | None = None


class PreviewOut(BaseModel):
    ok: bool = True
    cfm_id: str | None = None
    rest_id: str | None = None
    rest_name: str | None = None
    items: list[CartLineOut] = Field(default_factory=list)
    subtotal: int = 0
    delivery_fee: int = 0
    platform_fee: int = 0
    gst: int = 0
    total: int = 0
    eta_min: int = 0
    warnings: list[str] = Field(default_factory=list)
    needs_high_confirm: bool = False
    needs_budget_confirm: bool = False
    expires_at: str | None = None
    error: ErrOut | None = None


class OrdOut(BaseModel):
    ok: bool = True
    order_id: str | None = None
    status: str | None = None
    rest_id: str | None = None
    rest_name: str | None = None
    items: list[CartLineOut] = Field(default_factory=list)
    subtotal: int = 0
    delivery_fee: int = 0
    platform_fee: int = 0
    gst: int = 0
    total: int = 0
    eta_min: int = 0
    addr: str | None = None
    placed_at: str | None = None
    cancelled_at: str | None = None
    can_cancel: bool = False
    error: ErrOut | None = None


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class CartAddIn(BaseModel):
    dish_id: str
    qty: int = Field(default=1, ge=0, le=50)
    replace_cart: bool = False


class PlaceIn(BaseModel):
    cfm_id: str
    high_ok: bool = False
    over_ok: bool = False
