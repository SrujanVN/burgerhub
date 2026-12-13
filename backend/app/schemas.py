from datetime import datetime
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class VariantOut(BaseModel):
    id: int
    name: str
    price_delta: Decimal
    model_config = ConfigDict(from_attributes=True)


class CategoryOut(BaseModel):
    id: int
    name: str
    sort_order: int
    model_config = ConfigDict(from_attributes=True)


class MenuItemOut(BaseModel):
    id: int
    name: str
    description: str | None
    price: Decimal
    vegetarian: bool
    available: bool
    bestseller: bool
    image_url: str | None
    category: CategoryOut
    variants: list[VariantOut]
    model_config = ConfigDict(from_attributes=True)


class OrderLineIn(BaseModel):
    menu_item_id: int
    quantity: int = Field(ge=1, le=50)
    variant_id: int | None = None
    customizations: str | None = Field(default=None, max_length=500)


class OrderCreate(BaseModel):
    customer_name: str = Field(min_length=2, max_length=160)
    customer_email: str | None = None
    customer_phone: str = Field(min_length=7, max_length=32)
    fulfillment: str = "pickup"
    address: str | None = None
    payment_method: str = "cash_on_pickup"
    notes: str | None = Field(default=None, max_length=1000)
    items: list[OrderLineIn] = Field(min_length=1, max_length=40)


class OrderStatusUpdate(BaseModel):
    status: str


class MenuItemCreate(BaseModel):
    category_id: int
    name: str = Field(min_length=2, max_length=180)
    description: str | None = None
    price: Decimal = Field(gt=0)
    vegetarian: bool
    image_url: str | None = Field(default=None, max_length=500)
    available: bool = True
    bestseller: bool = False


class MenuItemUpdate(BaseModel):
    category_id: int | None = None
    name: str | None = Field(default=None, min_length=2, max_length=180)
    description: str | None = None
    price: Decimal | None = Field(default=None, gt=0)
    vegetarian: bool | None = None
    image_url: str | None = Field(default=None, max_length=500)
    available: bool | None = None
    bestseller: bool | None = None


class IngredientCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    unit: str = Field(min_length=1, max_length=24)
    reorder_level: Decimal = Field(default=Decimal("0"), ge=0)


class IngredientUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    unit: str | None = Field(default=None, min_length=1, max_length=24)
    reorder_level: Decimal | None = Field(default=None, ge=0)
    active: bool | None = None


class StockAdjustment(BaseModel):
    ingredient_id: int
    quantity_delta: Decimal
    note: str = Field(min_length=3, max_length=500)

    @field_validator("quantity_delta")
    @classmethod
    def nonzero_adjustment(cls, value: Decimal) -> Decimal:
        if value == 0:
            raise ValueError("Quantity adjustment cannot be zero.")
        return value


class RecipeLineInput(BaseModel):
    ingredient_id: int
    quantity: Decimal = Field(gt=0)


class RecipeUpdate(BaseModel):
    lines: list[RecipeLineInput] = Field(max_length=100)


class ExternalSaleCreate(BaseModel):
    channel: str
    external_reference: str | None = Field(default=None, max_length=100)
    gross_sales: Decimal = Field(ge=0)
    restaurant_discount: Decimal = Field(default=Decimal("0"), ge=0)
    platform_discount: Decimal = Field(default=Decimal("0"), ge=0)
    commission: Decimal = Field(default=Decimal("0"), ge=0)
    refund: Decimal = Field(default=Decimal("0"), ge=0)
    settlement: Decimal | None = Field(default=None, ge=0)
    sold_at: datetime


class SettlementCreate(BaseModel):
    channel: str
    expected_amount: Decimal = Field(ge=0)
    received_amount: Decimal | None = Field(default=None, ge=0)
    settled_at: datetime | None = None
    reference: str | None = Field(default=None, max_length=120)


class SupplierCreate(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    contact_name: str | None = None
    phone: str | None = None
    email: str | None = None
    notes: str | None = None


class PurchaseLineCreate(BaseModel):
    ingredient_id: int
    quantity_ordered: Decimal = Field(gt=0)
    unit_cost: Decimal = Field(ge=0)


class PurchaseOrderCreate(BaseModel):
    supplier_id: int | None = None
    lines: list[PurchaseLineCreate] = Field(min_length=1, max_length=100)


class PurchaseReceiptLine(BaseModel):
    purchase_order_line_id: int
    quantity_received: Decimal = Field(gt=0)
    expires_at: datetime | None = None


class PurchaseReceipt(BaseModel):
    lines: list[PurchaseReceiptLine] = Field(min_length=1, max_length=100)


class ReviewCreate(BaseModel):
    order_number: str = Field(min_length=8, max_length=32)
    phone: str = Field(min_length=7, max_length=32)
    menu_item_id: int | None = None
    rating: int = Field(ge=1, le=5)
    body: str | None = Field(default=None, max_length=2000)


class ReviewModeration(BaseModel):
    status: str
    admin_response: str | None = Field(default=None, max_length=2000)


class CustomerRegister(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=2, max_length=160)
    phone: str | None = Field(default=None, min_length=7, max_length=32)


class CustomerLogin(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class AddressCreate(BaseModel):
    label: str = Field(default="Home", min_length=1, max_length=40)
    recipient_name: str = Field(min_length=2, max_length=160)
    phone: str = Field(min_length=7, max_length=32)
    line1: str = Field(min_length=3, max_length=240)
    line2: str | None = Field(default=None, max_length=240)
    city: str = Field(min_length=2, max_length=120)
    state: str = Field(min_length=2, max_length=120)
    postal_code: str = Field(min_length=4, max_length=16)
    is_default: bool = False
