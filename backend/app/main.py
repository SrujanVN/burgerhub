import secrets
import csv
from datetime import date, datetime, time, timezone, timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import StringIO
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.db import get_db
from app.models import Address, AuditLog, ExternalSale, Favorite, Ingredient, InventoryBatch, InventoryMovement, MenuCategory, MenuItem, MenuVariant, OrderItem, OrderStatus, OrderStatusEvent, Payment, PurchaseOrder, PurchaseOrderLine, RecipeLine, RestaurantOrder, Review, Role, SalesChannel, Settlement, Supplier, User
from app.schemas import AddressCreate, CustomerLogin, CustomerRegister, ExternalSaleCreate, IngredientCreate, IngredientUpdate, MenuItemCreate, MenuItemOut, MenuItemUpdate, OrderCreate, OrderStatusUpdate, PurchaseOrderCreate, PurchaseReceipt, RecipeUpdate, ReviewCreate, ReviewModeration, SettlementCreate, StockAdjustment, SupplierCreate
from app.auth import current_user, hash_password, issue_token, optional_user, verify_password
from app.notifications import send_customer_thank_you, send_owner_order_email

app = FastAPI(title="The Burger Hub API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-Admin-Key", "Authorization"],
)


def require_admin(x_admin_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    # Admin operations remain closed until an owner-configured secret exists.
    if not settings.admin_api_key:
        raise HTTPException(status_code=503, detail="Admin access is not configured. Set ADMIN_API_KEY first.")
    if not x_admin_key or not secrets.compare_digest(x_admin_key, settings.admin_api_key):
        raise HTTPException(status_code=401, detail="Invalid admin credential.")
    return True


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/menu", response_model=list[MenuItemOut])
def menu(
    category: str | None = None,
    vegetarian: bool | None = None,
    search: str | None = Query(default=None, max_length=100),
    db: Session = Depends(get_db),
):
    stmt = select(MenuItem).join(MenuCategory).options(selectinload(MenuItem.category), selectinload(MenuItem.variants)).where(
        MenuCategory.active.is_(True)
    )
    if category:
        stmt = stmt.where(MenuCategory.name == category)
    if vegetarian is not None:
        stmt = stmt.where(MenuItem.vegetarian.is_(vegetarian))
    if search:
        stmt = stmt.where(MenuItem.name.ilike(f"%{search.strip()}%"))
    return db.scalars(stmt.order_by(MenuCategory.sort_order, MenuItem.name)).all()


@app.get("/api/categories")
def categories(db: Session = Depends(get_db)):
    return db.scalars(select(MenuCategory).where(MenuCategory.active.is_(True)).order_by(MenuCategory.sort_order)).all()


@app.get("/api/public-settings")
def public_settings():
    return {"tax_rate": settings.order_tax_rate, "delivery_enabled": settings.delivery_enabled,
            "payment_methods": ["cash_on_pickup"] + (["cash_on_delivery"] if settings.delivery_enabled else [])}


@app.post("/api/orders", status_code=201)
def create_order(payload: OrderCreate, db: Session = Depends(get_db), user: User | None = Depends(optional_user)):
    # The fallback also keeps direct function calls useful in isolated service tests.
    if not isinstance(user, User):
        user = None
    if payload.fulfillment not in {"pickup", "delivery"}:
        raise HTTPException(422, "Choose pickup or delivery.")
    if payload.fulfillment == "delivery" and (not settings.delivery_enabled or not payload.address):
        raise HTTPException(422, "Delivery is unavailable or an address is missing.")
    if payload.payment_method not in {"cash_on_pickup", "cash_on_delivery"}:
        raise HTTPException(422, "This payment method is not configured.")
    if payload.payment_method == "cash_on_delivery" and payload.fulfillment != "delivery":
        raise HTTPException(422, "Cash on delivery requires delivery.")

    order = RestaurantOrder(
        user_id=user.id if user else None,
        order_number=f"BH-{datetime.now(timezone.utc):%y%m%d}-{uuid4().hex[:12].upper()}",
        customer_name=payload.customer_name.strip(), customer_email=payload.customer_email,
        customer_phone=payload.customer_phone.strip(), fulfillment=payload.fulfillment,
        address=payload.address, payment_method=payload.payment_method, notes=payload.notes,
        channel=SalesChannel.WEBSITE, subtotal=Decimal("0"), tax=Decimal("0"), total=Decimal("0"),
    )
    subtotal = Decimal("0")
    for requested in payload.items:
        item = db.scalar(select(MenuItem).where(MenuItem.id == requested.menu_item_id, MenuItem.available.is_(True)))
        if not item:
            raise HTTPException(422, f"Menu item {requested.menu_item_id} is unavailable.")
        variant_name = None
        unit_price = item.price
        if requested.variant_id is not None:
            variant = db.scalar(select(MenuVariant).where(MenuVariant.id == requested.variant_id, MenuVariant.item_id == item.id))
            if not variant:
                raise HTTPException(422, f"Invalid option for {item.name}.")
            unit_price += variant.price_delta
            variant_name = variant.name
        subtotal += unit_price * requested.quantity
        order.items.append(OrderItem(menu_item_id=item.id, item_name=item.name, variant_name=variant_name,
                                     unit_price=unit_price, quantity=requested.quantity, customizations=requested.customizations))
    tax = (subtotal * Decimal(str(settings.order_tax_rate))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    order.subtotal, order.tax, order.total = subtotal, tax, subtotal + tax
    db.add(order)
    db.flush()
    db.add(Payment(order_id=order.id, method=payload.payment_method, status="pending", amount=order.total))
    db.add(OrderStatusEvent(order_id=order.id, from_status=None, to_status=OrderStatus.RECEIVED, note="Order received from website."))
    db.add(AuditLog(action="order.created", entity_type="order", entity_id=str(order.id), detail=order.order_number))
    db.commit()
    db.refresh(order)
    thank_you_status = send_customer_thank_you(order)
    owner_notification_status = send_owner_order_email(order)
    return {"order_number": order.order_number, "status": order.status.value, "subtotal": order.subtotal,
            "tax": order.tax, "total": order.total, "created_at": order.created_at,
            "thank_you_status": thank_you_status, "owner_notification_status": owner_notification_status}


@app.post("/api/auth/register", status_code=201)
def register_customer(payload: CustomerRegister, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if "@" not in email or "." not in email.rsplit("@", 1)[-1]:
        raise HTTPException(422, "Enter a valid email address.")
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "An account already exists for this email.")
    if payload.phone and db.scalar(select(User.id).where(User.phone == payload.phone.strip())):
        raise HTTPException(409, "An account already exists for this phone number.")
    role = db.scalar(select(Role).where(Role.name == "customer"))
    if role is None:
        role = Role(name="customer")
        db.add(role)
        db.flush()
    user = User(email=email, phone=payload.phone.strip() if payload.phone else None,
                full_name=payload.full_name.strip(), password_hash=hash_password(payload.password), role_id=role.id)
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"access_token": issue_token(user), "token_type": "bearer", "user": _user_summary(user)}


@app.post("/api/auth/login")
def login_customer(payload: CustomerLogin, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email.strip().lower()))
    if not user or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Email or password is incorrect.")
    return {"access_token": issue_token(user), "token_type": "bearer", "user": _user_summary(user)}


def _user_summary(user: User):
    return {"id": user.id, "email": user.email, "full_name": user.full_name, "phone": user.phone}


@app.get("/api/me")
def my_account(user: User = Depends(current_user)):
    return _user_summary(user)


@app.get("/api/me/orders")
def my_orders(db: Session = Depends(get_db), user: User = Depends(current_user)):
    orders = db.scalars(select(RestaurantOrder).options(selectinload(RestaurantOrder.items))
                        .where(RestaurantOrder.user_id == user.id).order_by(RestaurantOrder.created_at.desc()).limit(100)).all()
    return [{"order_number": o.order_number, "status": o.status.value, "created_at": o.created_at,
             "total": o.total, "items": [{"name": i.item_name, "quantity": i.quantity, "unit_price": i.unit_price} for i in o.items]} for o in orders]


@app.get("/api/me/addresses")
def my_addresses(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return db.scalars(select(Address).where(Address.user_id == user.id).order_by(Address.is_default.desc(), Address.id)).all()


@app.post("/api/me/addresses", status_code=201)
def add_address(payload: AddressCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if payload.is_default:
        db.query(Address).filter(Address.user_id == user.id).update({Address.is_default: False})
    address = Address(user_id=user.id, **payload.model_dump())
    db.add(address)
    db.commit()
    db.refresh(address)
    return address


@app.delete("/api/me/addresses/{address_id}", status_code=204)
def delete_address(address_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    address = db.scalar(select(Address).where(Address.id == address_id, Address.user_id == user.id))
    if not address:
        raise HTTPException(404, "Address not found.")
    db.delete(address)
    db.commit()


@app.get("/api/me/favorites")
def my_favorites(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return db.scalars(select(MenuItem).join(Favorite, Favorite.menu_item_id == MenuItem.id)
                      .options(selectinload(MenuItem.category), selectinload(MenuItem.variants))
                      .where(Favorite.user_id == user.id).order_by(MenuItem.name)).all()


@app.post("/api/me/favorites/{menu_item_id}", status_code=204)
def add_favorite(menu_item_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not db.get(MenuItem, menu_item_id):
        raise HTTPException(404, "Menu item not found.")
    if not db.scalar(select(Favorite.id).where(Favorite.user_id == user.id, Favorite.menu_item_id == menu_item_id)):
        db.add(Favorite(user_id=user.id, menu_item_id=menu_item_id))
        db.commit()


@app.delete("/api/me/favorites/{menu_item_id}", status_code=204)
def remove_favorite(menu_item_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    favorite = db.scalar(select(Favorite).where(Favorite.user_id == user.id, Favorite.menu_item_id == menu_item_id))
    if favorite:
        db.delete(favorite)
        db.commit()


@app.get("/api/orders/{order_number}")
def track_order(order_number: str, db: Session = Depends(get_db)):
    order = db.scalar(select(RestaurantOrder).options(selectinload(RestaurantOrder.items)).where(RestaurantOrder.order_number == order_number))
    if not order:
        raise HTTPException(404, "Order not found.")
    return {"order_number": order.order_number, "status": order.status.value, "created_at": order.created_at,
            "total": order.total, "items": [{"name": i.item_name, "quantity": i.quantity, "unit_price": i.unit_price} for i in order.items]}


@app.post("/api/reviews", status_code=201)
def create_review(payload: ReviewCreate, db: Session = Depends(get_db)):
    order = db.scalar(select(RestaurantOrder).where(RestaurantOrder.order_number == payload.order_number))
    if not order or not secrets.compare_digest(order.customer_phone, payload.phone.strip()):
        raise HTTPException(404, "Completed order not found.")
    if order.status != OrderStatus.COMPLETED:
        raise HTTPException(409, "Reviews open after an order is completed.")
    if payload.menu_item_id is not None and not db.scalar(select(OrderItem.id).where(
            OrderItem.order_id == order.id, OrderItem.menu_item_id == payload.menu_item_id)):
        raise HTTPException(422, "You can review only an item included in this order.")
    existing = select(Review.id).where(Review.order_id == order.id)
    existing = existing.where(Review.menu_item_id.is_(None) if payload.menu_item_id is None else Review.menu_item_id == payload.menu_item_id)
    if db.scalar(existing):
        raise HTTPException(409, "A review has already been submitted for this order and item.")
    review = Review(order_id=order.id, menu_item_id=payload.menu_item_id, rating=payload.rating,
                    body=payload.body, status="pending")
    db.add(review)
    db.commit()
    return {"id": review.id, "status": review.status, "verified_purchase": True}


@app.get("/api/reviews")
def public_reviews(menu_item_id: int | None = None, db: Session = Depends(get_db)):
    stmt = select(Review).where(Review.status == "approved").order_by(Review.created_at.desc()).limit(100)
    if menu_item_id is not None:
        stmt = stmt.where(Review.menu_item_id == menu_item_id)
    return [{"id": review.id, "rating": review.rating, "body": review.body,
             "verified_purchase": review.order_id is not None, "admin_response": review.admin_response,
             "created_at": review.created_at} for review in db.scalars(stmt).all()]


@app.get("/api/admin/orders", dependencies=[Depends(require_admin)])
def admin_orders(order_date: date | None = None, db: Session = Depends(get_db)):
    stmt = select(RestaurantOrder).options(selectinload(RestaurantOrder.items))
    if order_date:
        local_start = datetime.combine(order_date, time.min, tzinfo=ZoneInfo(settings.restaurant_timezone))
        utc_start = local_start.astimezone(timezone.utc)
        utc_end = utc_start + timedelta(days=1)
        stmt = stmt.where(RestaurantOrder.created_at >= utc_start, RestaurantOrder.created_at < utc_end)
    orders = db.scalars(stmt.order_by(RestaurantOrder.created_at.desc()).limit(500)).all()
    return [{"order_number": o.order_number, "customer_name": o.customer_name, "customer_phone": o.customer_phone,
             "status": o.status.value, "total": o.total, "created_at": o.created_at,
             "items": [{"name": i.item_name, "quantity": i.quantity, "unit_price": i.unit_price} for i in o.items]} for o in orders]


@app.patch("/api/admin/orders/{order_number}/status", dependencies=[Depends(require_admin)])
def update_order_status(order_number: str, payload: OrderStatusUpdate, db: Session = Depends(get_db)):
    try:
        status = OrderStatus(payload.status)
    except ValueError:
        raise HTTPException(422, "Unknown order status.")
    order = db.scalar(select(RestaurantOrder).where(RestaurantOrder.order_number == order_number))
    if not order:
        raise HTTPException(404, "Order not found.")
    allowed = {
        OrderStatus.RECEIVED: {OrderStatus.CONFIRMED, OrderStatus.CANCELLED},
        OrderStatus.CONFIRMED: {OrderStatus.PREPARING, OrderStatus.CANCELLED},
        OrderStatus.PREPARING: {OrderStatus.READY, OrderStatus.CANCELLED},
        OrderStatus.READY: {OrderStatus.OUT_FOR_DELIVERY, OrderStatus.COMPLETED},
        OrderStatus.OUT_FOR_DELIVERY: {OrderStatus.COMPLETED},
        OrderStatus.COMPLETED: set(), OrderStatus.CANCELLED: set(),
    }
    if status not in allowed[order.status]:
        raise HTTPException(409, f"Cannot move an order from {order.status.value} to {status.value}.")
    inventory_deducted = False
    inventory_note = None
    if status == OrderStatus.COMPLETED:
        order_items = db.scalars(select(OrderItem).where(OrderItem.order_id == order.id)).all()
        item_ids = {line.menu_item_id for line in order_items if line.menu_item_id is not None}
        recipe_rows = db.scalars(select(RecipeLine).where(RecipeLine.menu_item_id.in_(item_ids))).all() if item_ids else []
        recipe_by_item: dict[int, list[RecipeLine]] = {}
        for line in recipe_rows:
            recipe_by_item.setdefault(line.menu_item_id, []).append(line)
        missing = item_ids - set(recipe_by_item)
        if missing or any(line.menu_item_id is None for line in order_items):
            inventory_note = "Inventory was not deducted because one or more items have no configured recipe."
        else:
            required: dict[int, Decimal] = {}
            for order_line in order_items:
                for recipe_line in recipe_by_item[order_line.menu_item_id]:
                    required[recipe_line.ingredient_id] = required.get(recipe_line.ingredient_id, Decimal("0")) + recipe_line.quantity * order_line.quantity
            batches_by_ingredient: dict[int, list[InventoryBatch]] = {}
            for ingredient_id, quantity in required.items():
                batches = db.scalars(select(InventoryBatch).where(InventoryBatch.ingredient_id == ingredient_id,
                    InventoryBatch.quantity_remaining > 0).order_by(InventoryBatch.expires_at.is_(None),
                    InventoryBatch.expires_at, InventoryBatch.received_at).with_for_update()).all()
                available = sum((batch.quantity_remaining for batch in batches), Decimal("0"))
                if available < quantity:
                    ingredient = db.get(Ingredient, ingredient_id)
                    raise HTTPException(409, f"Not enough {ingredient.name if ingredient else 'ingredient'} in stock to complete this order. Reconcile stock first.")
                batches_by_ingredient[ingredient_id] = batches
            for ingredient_id, quantity in required.items():
                remaining = quantity
                for batch in batches_by_ingredient[ingredient_id]:
                    used = min(batch.quantity_remaining, remaining)
                    batch.quantity_remaining -= used
                    remaining -= used
                    if remaining == 0:
                        break
                db.add(InventoryMovement(ingredient_id=ingredient_id, quantity_delta=-quantity,
                                         reason="order_consumption", order_id=order.id))
            inventory_deducted = bool(required)
    previous = order.status
    order.status = status
    db.add(OrderStatusEvent(order_id=order.id, from_status=previous, to_status=status))
    db.add(AuditLog(action="order.status_changed", entity_type="order", entity_id=str(order.id), detail=f"{previous.value} -> {status.value}"))
    db.commit()
    return {"order_number": order.order_number, "status": order.status.value,
            "inventory_deducted": inventory_deducted if status == OrderStatus.COMPLETED else None,
            "inventory_note": inventory_note}


@app.get("/api/admin/menu", response_model=list[MenuItemOut], dependencies=[Depends(require_admin)])
def admin_menu(db: Session = Depends(get_db)):
    stmt = select(MenuItem).options(selectinload(MenuItem.category), selectinload(MenuItem.variants)).order_by(MenuItem.category_id, MenuItem.name)
    return db.scalars(stmt).all()


@app.post("/api/admin/menu", response_model=MenuItemOut, status_code=201, dependencies=[Depends(require_admin)])
def create_menu_item(payload: MenuItemCreate, db: Session = Depends(get_db)):
    if not db.get(MenuCategory, payload.category_id):
        raise HTTPException(422, "Menu category not found.")
    item = MenuItem(**payload.model_dump())
    db.add(item)
    db.commit()
    return db.scalar(select(MenuItem).options(selectinload(MenuItem.category), selectinload(MenuItem.variants)).where(MenuItem.id == item.id))


@app.patch("/api/admin/menu/{item_id}", response_model=MenuItemOut, dependencies=[Depends(require_admin)])
def update_menu_item(item_id: int, payload: MenuItemUpdate, db: Session = Depends(get_db)):
    item = db.get(MenuItem, item_id)
    if not item:
        raise HTTPException(404, "Menu item not found.")
    updates = payload.model_dump(exclude_unset=True)
    if updates.get("category_id") is not None and not db.get(MenuCategory, updates["category_id"]):
        raise HTTPException(422, "Menu category not found.")
    for field, value in updates.items():
        if value is not None or field in {"description", "image_url"}:
            setattr(item, field, value)
    db.commit()
    return db.scalar(select(MenuItem).options(selectinload(MenuItem.category), selectinload(MenuItem.variants)).where(MenuItem.id == item.id))


@app.get("/api/admin/ingredients", dependencies=[Depends(require_admin)])
def admin_ingredients(db: Session = Depends(get_db)):
    ingredients = db.scalars(select(Ingredient).order_by(Ingredient.name)).all()
    result = []
    for ingredient in ingredients:
        stock = db.scalar(select(func.coalesce(func.sum(InventoryBatch.quantity_remaining), 0)).where(InventoryBatch.ingredient_id == ingredient.id))
        recipe_count = db.scalar(select(func.count(RecipeLine.id)).where(RecipeLine.ingredient_id == ingredient.id))
        result.append({"id": ingredient.id, "name": ingredient.name, "unit": ingredient.unit,
                       "reorder_level": ingredient.reorder_level, "on_hand": stock,
                       "low_stock": ingredient.reorder_level > 0 and stock <= ingredient.reorder_level,
                       "out_of_stock": stock <= 0, "active": ingredient.active, "recipe_count": recipe_count})
    return result


@app.post("/api/admin/ingredients", status_code=201, dependencies=[Depends(require_admin)])
def create_ingredient(payload: IngredientCreate, db: Session = Depends(get_db)):
    if db.scalar(select(Ingredient.id).where(func.lower(Ingredient.name) == payload.name.lower())):
        raise HTTPException(409, "An ingredient with this name already exists.")
    ingredient = Ingredient(**payload.model_dump())
    db.add(ingredient)
    db.commit()
    return {"id": ingredient.id, "name": ingredient.name, "unit": ingredient.unit,
            "reorder_level": ingredient.reorder_level, "on_hand": Decimal("0"), "low_stock": False, "out_of_stock": True}


@app.patch("/api/admin/ingredients/{ingredient_id}", dependencies=[Depends(require_admin)])
def update_ingredient(ingredient_id: int, payload: IngredientUpdate, db: Session = Depends(get_db)):
    ingredient = db.get(Ingredient, ingredient_id)
    if not ingredient:
        raise HTTPException(404, "Ingredient not found.")
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(ingredient, field, value)
    db.commit()
    return {"id": ingredient.id, "name": ingredient.name, "unit": ingredient.unit,
            "reorder_level": ingredient.reorder_level, "active": ingredient.active}


@app.post("/api/admin/inventory/adjust", dependencies=[Depends(require_admin)])
def adjust_inventory(payload: StockAdjustment, db: Session = Depends(get_db)):
    ingredient = db.get(Ingredient, payload.ingredient_id)
    if not ingredient or not ingredient.active:
        raise HTTPException(404, "Active ingredient not found.")
    delta = payload.quantity_delta
    if delta > 0:
        db.add(InventoryBatch(ingredient_id=ingredient.id, quantity_remaining=delta))
    else:
        remaining = -delta
        batches = db.scalars(select(InventoryBatch).where(InventoryBatch.ingredient_id == ingredient.id,
                                InventoryBatch.quantity_remaining > 0).order_by(
                                    InventoryBatch.expires_at.is_(None), InventoryBatch.expires_at,
                                    InventoryBatch.received_at).with_for_update()).all()
        available = sum((batch.quantity_remaining for batch in batches), Decimal("0"))
        if available < remaining:
            raise HTTPException(409, "Adjustment would reduce stock below zero.")
        for batch in batches:
            used = min(batch.quantity_remaining, remaining)
            batch.quantity_remaining -= used
            remaining -= used
            if remaining == 0:
                break
    db.add(InventoryMovement(ingredient_id=ingredient.id, quantity_delta=delta, reason="adjustment", note=payload.note))
    db.add(AuditLog(action="inventory.adjusted", entity_type="ingredient", entity_id=str(ingredient.id), detail=f"{delta} {ingredient.unit}: {payload.note}"))
    db.commit()
    return {"ingredient_id": ingredient.id, "quantity_delta": delta, "unit": ingredient.unit}


@app.get("/api/admin/menu/{item_id}/recipe", dependencies=[Depends(require_admin)])
def get_recipe(item_id: int, db: Session = Depends(get_db)):
    if not db.get(MenuItem, item_id):
        raise HTTPException(404, "Menu item not found.")
    rows = db.execute(select(RecipeLine, Ingredient).join(Ingredient, RecipeLine.ingredient_id == Ingredient.id)
                      .where(RecipeLine.menu_item_id == item_id).order_by(Ingredient.name)).all()
    return [{"ingredient_id": line.ingredient_id, "ingredient_name": ingredient.name, "unit": ingredient.unit,
             "quantity": line.quantity} for line, ingredient in rows]


@app.put("/api/admin/menu/{item_id}/recipe", dependencies=[Depends(require_admin)])
def set_recipe(item_id: int, payload: RecipeUpdate, db: Session = Depends(get_db)):
    if not db.get(MenuItem, item_id):
        raise HTTPException(404, "Menu item not found.")
    ids = [line.ingredient_id for line in payload.lines]
    if len(ids) != len(set(ids)):
        raise HTTPException(422, "Each ingredient can appear only once in a recipe.")
    if ids:
        found = set(db.scalars(select(Ingredient.id).where(Ingredient.id.in_(ids), Ingredient.active.is_(True))).all())
        if found != set(ids):
            raise HTTPException(422, "One or more ingredients are missing or inactive.")
    db.query(RecipeLine).filter(RecipeLine.menu_item_id == item_id).delete(synchronize_session=False)
    for line in payload.lines:
        db.add(RecipeLine(menu_item_id=item_id, ingredient_id=line.ingredient_id, quantity=line.quantity))
    db.add(AuditLog(action="recipe.updated", entity_type="menu_item", entity_id=str(item_id), detail=f"{len(payload.lines)} recipe lines"))
    db.commit()
    return get_recipe(item_id, db)


@app.get("/api/admin/suppliers", dependencies=[Depends(require_admin)])
def admin_suppliers(db: Session = Depends(get_db)):
    suppliers = db.scalars(select(Supplier).order_by(Supplier.name)).all()
    return [{"id": supplier.id, "name": supplier.name, "contact_name": supplier.contact_name,
             "phone": supplier.phone, "email": supplier.email, "notes": supplier.notes} for supplier in suppliers]


@app.post("/api/admin/suppliers", status_code=201, dependencies=[Depends(require_admin)])
def create_supplier(payload: SupplierCreate, db: Session = Depends(get_db)):
    if db.scalar(select(Supplier.id).where(func.lower(Supplier.name) == payload.name.lower())):
        raise HTTPException(409, "A supplier with this name already exists.")
    supplier = Supplier(**payload.model_dump())
    db.add(supplier)
    db.commit()
    return {"id": supplier.id, "name": supplier.name}


def _purchase_order_view(purchase: PurchaseOrder, db: Session):
    lines = db.execute(select(PurchaseOrderLine, Ingredient).join(Ingredient, Ingredient.id == PurchaseOrderLine.ingredient_id)
                       .where(PurchaseOrderLine.purchase_order_id == purchase.id).order_by(Ingredient.name)).all()
    return {"id": purchase.id, "supplier_id": purchase.supplier_id, "status": purchase.status, "total": purchase.total,
            "created_at": purchase.created_at, "lines": [{"id": line.id, "ingredient_id": ingredient.id,
                "ingredient_name": ingredient.name, "unit": ingredient.unit, "quantity_ordered": line.quantity_ordered,
                "quantity_received": line.quantity_received, "unit_cost": line.unit_cost} for line, ingredient in lines]}


@app.get("/api/admin/purchases", dependencies=[Depends(require_admin)])
def admin_purchases(db: Session = Depends(get_db)):
    purchases = db.scalars(select(PurchaseOrder).order_by(PurchaseOrder.created_at.desc()).limit(100)).all()
    return [_purchase_order_view(purchase, db) for purchase in purchases]


@app.post("/api/admin/purchases", status_code=201, dependencies=[Depends(require_admin)])
def create_purchase_order(payload: PurchaseOrderCreate, db: Session = Depends(get_db)):
    if payload.supplier_id is not None and not db.get(Supplier, payload.supplier_id):
        raise HTTPException(422, "Supplier not found.")
    ingredient_ids = [line.ingredient_id for line in payload.lines]
    if len(ingredient_ids) != len(set(ingredient_ids)):
        raise HTTPException(422, "Each ingredient can appear once per purchase order.")
    found = set(db.scalars(select(Ingredient.id).where(Ingredient.id.in_(ingredient_ids), Ingredient.active.is_(True))).all())
    if found != set(ingredient_ids):
        raise HTTPException(422, "One or more ingredients are missing or inactive.")
    total = sum((line.quantity_ordered * line.unit_cost for line in payload.lines), Decimal("0"))
    purchase = PurchaseOrder(supplier_id=payload.supplier_id, status="draft", total=total)
    db.add(purchase)
    db.flush()
    for line in payload.lines:
        db.add(PurchaseOrderLine(purchase_order_id=purchase.id, ingredient_id=line.ingredient_id,
            quantity_ordered=line.quantity_ordered, quantity_received=Decimal("0"), unit_cost=line.unit_cost))
    db.add(AuditLog(action="purchase_order.created", entity_type="purchase_order", entity_id=str(purchase.id)))
    db.commit()
    return _purchase_order_view(purchase, db)


@app.patch("/api/admin/purchases/{purchase_id}/order", dependencies=[Depends(require_admin)])
def mark_purchase_ordered(purchase_id: int, db: Session = Depends(get_db)):
    purchase = db.get(PurchaseOrder, purchase_id)
    if not purchase:
        raise HTTPException(404, "Purchase order not found.")
    if purchase.status != "draft":
        raise HTTPException(409, "Only draft purchase orders can be marked ordered.")
    purchase.status = "ordered"
    db.add(AuditLog(action="purchase_order.ordered", entity_type="purchase_order", entity_id=str(purchase.id)))
    db.commit()
    return _purchase_order_view(purchase, db)


@app.post("/api/admin/purchases/{purchase_id}/receive", dependencies=[Depends(require_admin)])
def receive_purchase_order(purchase_id: int, payload: PurchaseReceipt, db: Session = Depends(get_db)):
    purchase = db.get(PurchaseOrder, purchase_id)
    if not purchase:
        raise HTTPException(404, "Purchase order not found.")
    if purchase.status not in {"ordered", "partially_received"}:
        raise HTTPException(409, "Only ordered purchase orders can receive stock.")
    requested_ids = [line.purchase_order_line_id for line in payload.lines]
    if len(requested_ids) != len(set(requested_ids)):
        raise HTTPException(422, "A purchase line can appear only once per receipt.")
    received = 0
    for request_line in payload.lines:
        line = db.scalar(select(PurchaseOrderLine).where(PurchaseOrderLine.id == request_line.purchase_order_line_id,
            PurchaseOrderLine.purchase_order_id == purchase.id).with_for_update())
        if not line:
            raise HTTPException(422, "A received line does not belong to this purchase order.")
        remaining = line.quantity_ordered - line.quantity_received
        if request_line.quantity_received > remaining:
            ingredient = db.get(Ingredient, line.ingredient_id)
            raise HTTPException(422, f"Received quantity exceeds the remaining quantity for {ingredient.name if ingredient else 'ingredient'}.")
        line.quantity_received += request_line.quantity_received
        db.add(InventoryBatch(ingredient_id=line.ingredient_id, quantity_remaining=request_line.quantity_received,
                              unit_cost=line.unit_cost, expires_at=request_line.expires_at))
        db.add(InventoryMovement(ingredient_id=line.ingredient_id, quantity_delta=request_line.quantity_received,
                                 reason="purchase_receipt", note=f"Purchase order {purchase.id}"))
        received += 1
    all_lines = db.scalars(select(PurchaseOrderLine).where(PurchaseOrderLine.purchase_order_id == purchase.id)).all()
    purchase.status = "received" if all(line.quantity_received >= line.quantity_ordered for line in all_lines) else "partially_received"
    db.add(AuditLog(action="purchase_order.received", entity_type="purchase_order", entity_id=str(purchase.id), detail=f"{received} lines received"))
    db.commit()
    return _purchase_order_view(purchase, db)


@app.get("/api/admin/reviews", dependencies=[Depends(require_admin)])
def admin_reviews(status: str | None = None, db: Session = Depends(get_db)):
    stmt = select(Review).order_by(Review.created_at.desc()).limit(200)
    if status:
        stmt = stmt.where(Review.status == status)
    return [{"id": review.id, "rating": review.rating, "body": review.body,
             "status": review.status, "admin_response": review.admin_response,
             "order_number": db.scalar(select(RestaurantOrder.order_number).where(RestaurantOrder.id == review.order_id)),
             "created_at": review.created_at} for review in db.scalars(stmt).all()]


@app.patch("/api/admin/reviews/{review_id}", dependencies=[Depends(require_admin)])
def moderate_review(review_id: int, payload: ReviewModeration, db: Session = Depends(get_db)):
    if payload.status not in {"approved", "hidden", "removed"}:
        raise HTTPException(422, "Choose approved, hidden, or removed.")
    review = db.get(Review, review_id)
    if not review:
        raise HTTPException(404, "Review not found.")
    review.status = payload.status
    review.admin_response = payload.admin_response
    db.add(AuditLog(action="review.moderated", entity_type="review", entity_id=str(review.id), detail=payload.status))
    db.commit()
    return {"id": review.id, "status": review.status, "admin_response": review.admin_response}


def _external_sale(payload: ExternalSaleCreate):
    try:
        channel = SalesChannel(payload.channel)
    except ValueError:
        raise HTTPException(422, "Choose Swiggy, Zomato, or in-store for an external sale.")
    if channel == SalesChannel.WEBSITE:
        raise HTTPException(422, "Website orders are recorded through checkout.")
    return ExternalSale(channel=channel, external_reference=payload.external_reference,
        gross_sales=payload.gross_sales, restaurant_discount=payload.restaurant_discount,
        platform_discount=payload.platform_discount, commission=payload.commission,
        refund=payload.refund, settlement=payload.settlement, sold_at=payload.sold_at)


@app.post("/api/admin/sales", status_code=201, dependencies=[Depends(require_admin)])
def create_external_sale(payload: ExternalSaleCreate, db: Session = Depends(get_db)):
    sale = _external_sale(payload)
    if sale.external_reference and db.scalar(select(ExternalSale.id).where(
            ExternalSale.channel == sale.channel, ExternalSale.external_reference == sale.external_reference)):
        raise HTTPException(409, "This source reference has already been imported.")
    db.add(sale)
    db.commit()
    return {"id": sale.id, "channel": sale.channel.value, "gross_sales": sale.gross_sales, "settlement": sale.settlement}


@app.post("/api/admin/sales/import.csv", dependencies=[Depends(require_admin)])
async def import_external_sales(file: UploadFile = File(...), db: Session = Depends(get_db)):
    content = await file.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(413, "CSV file must be 5 MB or smaller.")
    try:
        reader = csv.DictReader(StringIO(content.decode("utf-8-sig")))
    except UnicodeDecodeError:
        raise HTTPException(400, "Upload a UTF-8 CSV file.")
    required = {"channel", "external_reference", "gross_sales", "sold_at"}
    if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
        raise HTTPException(422, "CSV needs channel, external_reference, gross_sales, and sold_at columns.")
    seen: set[str] = set()
    pending: list[ExternalSale] = []
    errors: list[dict[str, str | int]] = []
    for line_number, row in enumerate(reader, start=2):
        if line_number > 5001:
            errors.append({"line": line_number, "error": "CSV is limited to 5,000 data rows."})
            break
        reference = (row.get("external_reference") or "").strip()
        if not reference:
            errors.append({"line": line_number, "error": "An external reference is required for duplicate detection."})
            continue
        if not (row.get("settlement") or "").strip():
            row["settlement"] = None
        try:
            payload = ExternalSaleCreate.model_validate(row)
            sale = _external_sale(payload)
            reference_key = f"{sale.channel.value}:{reference}"
            if reference_key in seen or db.scalar(select(ExternalSale.id).where(
                    ExternalSale.channel == sale.channel, ExternalSale.external_reference == reference)):
                errors.append({"line": line_number, "error": f"Duplicate source reference: {reference}"})
                continue
            seen.add(reference_key)
            pending.append(sale)
        except (ValueError, TypeError) as exc:
            errors.append({"line": line_number, "error": str(exc)[:240]})
        except HTTPException as exc:
            errors.append({"line": line_number, "error": str(exc.detail)})
    db.add_all(pending)
    db.commit()
    return {"imported": len(pending), "errors": errors}


@app.post("/api/admin/settlements", status_code=201, dependencies=[Depends(require_admin)])
def create_settlement(payload: SettlementCreate, db: Session = Depends(get_db)):
    try:
        channel = SalesChannel(payload.channel)
    except ValueError:
        raise HTTPException(422, "Unknown sales channel.")
    if channel == SalesChannel.WEBSITE:
        raise HTTPException(422, "Website cash/card receipts are not platform settlements.")
    settlement = Settlement(channel=channel, expected_amount=payload.expected_amount,
        received_amount=payload.received_amount, settled_at=payload.settled_at, reference=payload.reference)
    db.add(settlement)
    db.commit()
    return {"id": settlement.id, "channel": settlement.channel.value,
            "expected_amount": settlement.expected_amount, "received_amount": settlement.received_amount}


@app.get("/api/admin/overview", dependencies=[Depends(require_admin)])
def admin_overview(db: Session = Depends(get_db)):
    local_tz = ZoneInfo(settings.restaurant_timezone)
    now = datetime.now(local_tz)
    start = datetime.combine(now.date(), time.min, tzinfo=local_tz).astimezone(timezone.utc)
    orders = db.scalars(select(RestaurantOrder).where(RestaurantOrder.created_at >= start)).all()
    paid_orders = [o for o in orders if o.status not in {OrderStatus.CANCELLED}]
    by_status = {status.value: sum(o.status == status for o in orders) for status in OrderStatus}
    channel_rows = db.execute(select(RestaurantOrder.channel, func.count(RestaurantOrder.id), func.coalesce(func.sum(RestaurantOrder.total), 0))
                              .where(RestaurantOrder.created_at >= start, RestaurantOrder.status != OrderStatus.CANCELLED)
                              .group_by(RestaurantOrder.channel)).all()
    return {"date": now.date().isoformat(), "sales": str(sum((o.total for o in paid_orders), Decimal("0"))),
            "orders": len(orders), "average_order_value": str((sum((o.total for o in paid_orders), Decimal("0")) / len(paid_orders)).quantize(Decimal("0.01")) if paid_orders else Decimal("0")),
            "by_status": by_status, "channels": [{"channel": c.value, "orders": count, "gross_sales": str(total)} for c, count, total in channel_rows],
            "inventory_alerts": [], "inventory_note": "No ingredient stock or recipes are configured yet."}


def _daily_close_data(day: date, db: Session):
    local_tz = ZoneInfo(settings.restaurant_timezone)
    start = datetime.combine(day, time.min, tzinfo=local_tz).astimezone(timezone.utc)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=local_tz).astimezone(timezone.utc)
    orders = db.scalars(select(RestaurantOrder).where(RestaurantOrder.created_at >= start, RestaurantOrder.created_at < end)).all()
    valid_orders = [order for order in orders if order.status != OrderStatus.CANCELLED]
    platform_rows = db.execute(select(ExternalSale.channel, func.count(ExternalSale.id),
        func.coalesce(func.sum(ExternalSale.gross_sales), 0), func.coalesce(func.sum(ExternalSale.restaurant_discount), 0),
        func.coalesce(func.sum(ExternalSale.platform_discount), 0), func.coalesce(func.sum(ExternalSale.commission), 0),
        func.coalesce(func.sum(ExternalSale.refund), 0), func.coalesce(func.sum(ExternalSale.settlement), 0))
        .where(ExternalSale.sold_at >= start, ExternalSale.sold_at < end).group_by(ExternalSale.channel)).all()
    channels = {channel.value: {"orders": count, "gross_sales": str(gross), "restaurant_discounts": str(restaurant_discount),
        "platform_discounts": str(platform_discount), "commissions": str(commission), "refunds": str(refund),
        "recorded_settlement": str(settlement)} for channel, count, gross, restaurant_discount, platform_discount, commission, refund, settlement in platform_rows}
    website_count = sum(order.channel == SalesChannel.WEBSITE for order in valid_orders)
    website_value = sum((order.total for order in valid_orders if order.channel == SalesChannel.WEBSITE), Decimal("0"))
    channels[SalesChannel.WEBSITE.value] = {"orders": website_count, "gross_sales": str(website_value),
        "restaurant_discounts": "0.00", "platform_discounts": "0.00", "commissions": "0.00", "refunds": "0.00", "recorded_settlement": "0.00"}
    sales_gross = sum((order.total for order in valid_orders), Decimal("0")) + sum((Decimal(row[2]) for row in platform_rows), Decimal("0"))
    received_settlement = db.scalar(select(func.coalesce(func.sum(Settlement.received_amount), 0)).where(
        Settlement.settled_at >= start, Settlement.settled_at < end, Settlement.received_amount.is_not(None)))
    movement_rows = db.execute(select(Ingredient.name, Ingredient.unit, func.sum(-InventoryMovement.quantity_delta))
        .join(Ingredient, Ingredient.id == InventoryMovement.ingredient_id)
        .where(InventoryMovement.reason == "order_consumption", InventoryMovement.created_at >= start,
               InventoryMovement.created_at < end).group_by(Ingredient.name, Ingredient.unit).order_by(Ingredient.name)).all()
    low_stock = []
    for ingredient in db.scalars(select(Ingredient).where(Ingredient.active.is_(True)).order_by(Ingredient.name)).all():
        on_hand = db.scalar(select(func.coalesce(func.sum(InventoryBatch.quantity_remaining), 0)).where(InventoryBatch.ingredient_id == ingredient.id))
        if ingredient.reorder_level > 0 and on_hand <= ingredient.reorder_level:
            low_stock.append({"ingredient": ingredient.name, "on_hand": str(on_hand), "unit": ingredient.unit,
                              "reorder_level": str(ingredient.reorder_level)})
    purchase_count = db.scalar(select(func.count(PurchaseOrder.id)).where(PurchaseOrder.created_at >= start, PurchaseOrder.created_at < end)) or 0
    review_count = db.scalar(select(func.count(Review.id)).where(Review.created_at >= start, Review.created_at < end)) or 0
    return {"date": day.isoformat(), "timezone": settings.restaurant_timezone, "gross_order_value": str(sales_gross),
        "website_order_count": website_count, "website_order_value": str(website_value), "channels": channels,
        "received_settlement": str(received_settlement),
        "settlement_note": "Actual receipts come from recorded settlement records; platform gross sales and estimated settlements are kept separate.",
        "food_consumption": [{"ingredient": name, "quantity": str(quantity), "unit": unit} for name, unit, quantity in movement_rows],
        "low_stock": low_stock, "purchase_orders_placed": purchase_count, "reviews_received": review_count,
        "profitability": None, "profitability_note": "Profit is not calculated until recipe, packaging, channel, discount, and operating costs are configured."}


@app.get("/api/admin/reports/daily-close", dependencies=[Depends(require_admin)])
def daily_close(day: date | None = None, db: Session = Depends(get_db)):
    report_day = day or datetime.now(ZoneInfo(settings.restaurant_timezone)).date()
    return _daily_close_data(report_day, db)


@app.get("/api/admin/reports/daily-close.csv", dependencies=[Depends(require_admin)])
def daily_close_csv(day: date | None = None, db: Session = Depends(get_db)):
    report_day = day or datetime.now(ZoneInfo(settings.restaurant_timezone)).date()
    report = _daily_close_data(report_day, db)
    stream = StringIO()
    writer = csv.writer(stream)
    def safe(value):
        text = str(value)
        return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text
    writer.writerow(["Metric", "Value"])
    for key in ["date", "timezone", "gross_order_value", "website_order_count", "website_order_value", "received_settlement", "purchase_orders_placed", "reviews_received", "profitability_note"]:
        writer.writerow([safe(key), safe(report[key])])
    for channel, values in report["channels"].items():
        for metric, value in values.items():
            writer.writerow([safe(f"{channel}.{metric}"), safe(value)])
    for row in report["food_consumption"]:
        writer.writerow([safe(f"food_consumption.{row['ingredient']} ({row['unit']})"), safe(row["quantity"])])
    for row in report["low_stock"]:
        writer.writerow([safe(f"low_stock.{row['ingredient']} ({row['unit']})"), safe(row["on_hand"])])
    return Response(stream.getvalue(), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=burgerhub-close-{report_day.isoformat()}.csv"})
