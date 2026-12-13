import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.main import add_favorite, admin_orders, create_external_sale, create_order, create_review, create_settlement, daily_close, daily_close_csv, create_purchase_order, login_customer, mark_purchase_ordered, menu, moderate_review, public_reviews, receive_purchase_order, register_customer, require_admin, my_favorites, my_orders, update_order_status
from app.models import Ingredient, InventoryBatch, InventoryMovement, MenuCategory, MenuItem, MenuVariant, OrderItem, RecipeLine, RestaurantOrder, Review
from app.schemas import CustomerLogin, CustomerRegister, ExternalSaleCreate, OrderCreate, OrderStatusUpdate, PurchaseOrderCreate, PurchaseReceipt, ReviewCreate, ReviewModeration, SettlementCreate
from fastapi.security import HTTPAuthorizationCredentials
from app.auth import current_user


@pytest.fixture
def db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    monkeypatch.setattr("app.main.settings.admin_api_key", "test-owner-key")
    monkeypatch.setattr("app.auth.settings.auth_secret", "test-secret-value-which-is-at-least-32-characters")
    yield session
    session.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


def add_seeded_menu(db):
    seed_data = json.loads(Path("app/menu_seed.json").read_text(encoding="utf-8"))
    for position, group in enumerate(seed_data):
        category = MenuCategory(name=group["category"], sort_order=position)
        db.add(category)
        db.flush()
        for row in group["items"]:
            item = MenuItem(category_id=category.id, name=row[0], price=row[1], vegetarian=row[2],
                            description=row[3] if len(row) > 3 and isinstance(row[3], str) else None)
            db.add(item)
            db.flush()
            for name, delta in (row[4] if len(row) > 4 else []):
                db.add(MenuVariant(item_id=item.id, name=name, price_delta=delta))
    db.commit()


def test_menu_filter_and_order_snapshot(db):
    add_seeded_menu(db)
    items = menu("Veg Burgers", True, None, db)
    assert items
    assert all(item.vegetarian and item.category.name == "Veg Burgers" for item in items)
    item = items[0]
    result = create_order(OrderCreate(customer_name="Test Customer", customer_phone="9876543210",
                                      payment_method="cash_on_pickup",
                                      items=[{"menu_item_id": item.id, "quantity": 2}]), db)
    assert Decimal(str(result["total"])) == item.price * 2
    snapshot = db.scalar(select(OrderItem).where(OrderItem.order_id == db.scalar(select(RestaurantOrder.id))))
    assert snapshot.item_name == item.name
    assert snapshot.unit_price == item.price


def test_rejects_unconfigured_delivery_and_payment(db):
    delivery = OrderCreate(customer_name="Test Customer", customer_phone="9876543210", fulfillment="delivery",
                           address="1 Main Street", payment_method="cash_on_delivery",
                           items=[{"menu_item_id": 1, "quantity": 1}])
    with pytest.raises(HTTPException) as exc:
        create_order(delivery, db)
    assert exc.value.status_code == 422
    payment = OrderCreate(customer_name="Test Customer", customer_phone="9876543210", payment_method="upi",
                          items=[{"menu_item_id": 1, "quantity": 1}])
    with pytest.raises(HTTPException) as exc:
        create_order(payment, db)
    assert exc.value.status_code == 422


def test_admin_routes_require_owner_key(db):
    with pytest.raises(HTTPException) as exc:
        require_admin(None, db)
    assert exc.value.status_code == 401
    with pytest.raises(HTTPException) as exc:
        require_admin("wrong", db)
    assert exc.value.status_code == 401
    assert admin_orders(db) == []


def test_completion_deducts_configured_recipe_once(db):
    category = MenuCategory(name="Test burgers", sort_order=0)
    db.add(category); db.flush()
    item = MenuItem(category_id=category.id, name="Test burger", price=100, vegetarian=True)
    ingredient = Ingredient(name="Test bun", unit="piece", reorder_level=1)
    db.add_all([item, ingredient]); db.flush()
    batch = InventoryBatch(ingredient_id=ingredient.id, quantity_remaining=10)
    db.add_all([batch, RecipeLine(menu_item_id=item.id, ingredient_id=ingredient.id, quantity=1)])
    db.commit()
    order = create_order(OrderCreate(customer_name="Test Customer", customer_phone="9876543210",
                                     payment_method="cash_on_pickup",
                                     items=[{"menu_item_id": item.id, "quantity": 2}]), db)
    for status in ["confirmed", "preparing", "ready"]:
        update_order_status(order["order_number"], OrderStatusUpdate(status=status), db)
    completed = update_order_status(order["order_number"], OrderStatusUpdate(status="completed"), db)
    assert completed["inventory_deducted"] is True
    assert batch.quantity_remaining == Decimal("8.000")
    assert len(db.scalars(select(InventoryMovement).where(InventoryMovement.order_id == db.scalar(select(RestaurantOrder.id)))).all()) == 1
    with pytest.raises(HTTPException) as exc:
        update_order_status(order["order_number"], OrderStatusUpdate(status="completed"), db)
    assert exc.value.status_code == 409
    assert batch.quantity_remaining == Decimal("8.000")


def test_purchase_receipt_updates_stock_and_blocks_overreceipt(db):
    ingredient = Ingredient(name="Potato", unit="kg", reorder_level=2)
    db.add(ingredient); db.commit()
    purchase = create_purchase_order(PurchaseOrderCreate(lines=[{"ingredient_id": ingredient.id,
        "quantity_ordered": 5, "unit_cost": 40}]), db)
    mark_purchase_ordered(purchase["id"], db)
    line_id = purchase["lines"][0]["id"]
    result = receive_purchase_order(purchase["id"], PurchaseReceipt(lines=[{
        "purchase_order_line_id": line_id, "quantity_received": 5,
    }]), db)
    assert result["status"] == "received"
    assert db.scalar(select(InventoryBatch.quantity_remaining).where(InventoryBatch.ingredient_id == ingredient.id)) == Decimal("5.000")
    with pytest.raises(HTTPException) as exc:
        receive_purchase_order(purchase["id"], PurchaseReceipt(lines=[{
            "purchase_order_line_id": line_id, "quantity_received": 1,
        }]), db)
    assert exc.value.status_code == 409


def test_daily_close_separates_platform_sales_and_cash_received(db):
    now = datetime.now(timezone.utc)
    create_external_sale(ExternalSaleCreate(channel="zomato", external_reference="Z-100",
        gross_sales=500, restaurant_discount=20, platform_discount=10, commission=100,
        refund=0, settlement=370, sold_at=now), db)
    create_settlement(SettlementCreate(channel="zomato", expected_amount=370, received_amount=370,
        settled_at=now, reference="PAYOUT-1"), db)
    day = now.astimezone(ZoneInfo("Asia/Kolkata")).date()
    report = daily_close(day, db)
    assert report["channels"]["zomato"]["gross_sales"] == "500.00"
    assert report["channels"]["zomato"]["commissions"] == "100.00"
    assert report["received_settlement"] == "370.00"
    csv_report = daily_close_csv(day, db)
    assert csv_report.media_type == "text/csv"
    assert "zomato.gross_sales,500.00" in csv_report.body.decode()


def test_verified_customer_review_requires_completed_order_and_moderation(db):
    category = MenuCategory(name="Review tests", sort_order=0)
    db.add(category); db.flush()
    item = MenuItem(category_id=category.id, name="Review test item", price=100, vegetarian=True)
    db.add(item); db.commit()
    order = create_order(OrderCreate(customer_name="Test Customer", customer_phone="9876543210",
        payment_method="cash_on_pickup", items=[{"menu_item_id": item.id, "quantity": 1}]), db)
    with pytest.raises(HTTPException) as exc:
        create_review(ReviewCreate(order_number=order["order_number"], phone="9876543210", rating=5), db)
    assert exc.value.status_code == 409
    for status in ["confirmed", "preparing", "ready", "completed"]:
        update_order_status(order["order_number"], OrderStatusUpdate(status=status), db)
    review = create_review(ReviewCreate(order_number=order["order_number"], phone="9876543210",
        menu_item_id=item.id, rating=5, body="Loved it."), db)
    assert review["verified_purchase"] is True
    assert public_reviews(None, db) == []
    with pytest.raises(HTTPException) as exc:
        create_review(ReviewCreate(order_number=order["order_number"], phone="9876543210",
            menu_item_id=item.id, rating=4), db)
    assert exc.value.status_code == 409
    moderate_review(review["id"], ReviewModeration(status="approved", admin_response="Thanks for visiting!"), db)
    published = public_reviews(item.id, db)
    assert len(published) == 1
    assert published[0]["verified_purchase"] is True
    assert published[0]["admin_response"] == "Thanks for visiting!"


def test_customer_accounts_link_orders_and_keep_favorites_private(db):
    category = MenuCategory(name="Account tests", sort_order=0)
    db.add(category); db.flush()
    item = MenuItem(category_id=category.id, name="Account item", price=80, vegetarian=True)
    db.add(item); db.commit()
    registered = register_customer(CustomerRegister(email="Test@Example.com", password="long-secure-pass",
        full_name="Test Account", phone="9876543210"), db)
    assert registered["user"]["email"] == "test@example.com"
    logged_in = login_customer(CustomerLogin(email="TEST@example.com", password="long-secure-pass"), db)
    user = current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=logged_in["access_token"]), db)
    order = create_order(OrderCreate(customer_name=user.full_name, customer_email=user.email,
        customer_phone=user.phone, payment_method="cash_on_pickup", items=[{"menu_item_id": item.id, "quantity": 1}]), db, user)
    add_favorite(item.id, db, user)
    assert len(my_orders(db, user)) == 1
    assert [saved.id for saved in my_favorites(db, user)] == [item.id]
    assert db.scalar(select(RestaurantOrder).where(RestaurantOrder.order_number == order["order_number"])).user_id == user.id
