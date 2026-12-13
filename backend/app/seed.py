import json
from pathlib import Path

from sqlalchemy import select

from app.db import Base, SessionLocal, engine
from app.models import MenuCategory, MenuItem, MenuVariant, Role

CATEGORY_IMAGES = {
    "Non-Veg Starters": "/images/google-items/fried-chicken.jpg",
    "Veg Starters": "/images/google-items/momos.jpg",
    "Non-Veg Burgers": "/images/google-items/burger.jpg",
    "Veg Burgers": "/images/google-items/veg-burger.jpg",
    "Sandwiches": "/images/google-items/sandwich.jpg",
    "Pasta": "/images/google-items/pasta.jpg",
    "Pizza": "/images/google-items/pizza.jpg",
    "Rice Bowls": "/images/google-items/rice-bowl.jpg",
    "Wraps": "/images/google-items/wrap.jpg",
    "Salads": "/images/google-items/salad.jpg",
    "Combos": "/images/google-items/burger.jpg",
    "Omelettes": "/images/google-items/sandwich.jpg",
    "Garlic Breads": "/images/google-items/sandwich.jpg",
    "Desserts": "/images/google-items/brownies.jpg",
    "Coolers": "/images/google-items/mocktail.jpg",
    "Shakes": "/images/google-items/milkshake.jpg",
    "Blends": "/images/google-items/milkshake.jpg",
    "Mocktails": "/images/google-items/mocktail.jpg",
    "Boba Bubble Tea": "/images/google-items/boba.jpg",
    "Coffee": "/images/google-items/coffee.jpg",
    "Extras": "/images/google-items/burger.jpg",
}
ITEM_IMAGE_SOURCES = json.loads(Path(__file__).with_name("item_image_sources.json").read_text(encoding="utf-8"))


def image_for(category: str, name: str) -> str | None:
    return ITEM_IMAGE_SOURCES.get(category, {}).get(name, {}).get("image_url") or CATEGORY_IMAGES.get(category)


def seed():
    if str(engine.url).startswith("sqlite"):
        Base.metadata.create_all(bind=engine)
    data = json.loads(Path(__file__).with_name("menu_seed.json").read_text(encoding="utf-8"))
    with SessionLocal.begin() as db:
        if db.scalar(select(Role).where(Role.name == "customer")) is None:
            db.add(Role(name="customer"))
        for position, group in enumerate(data):
            category = db.scalar(select(MenuCategory).where(MenuCategory.name == group["category"]))
            if category is None:
                category = MenuCategory(name=group["category"], sort_order=position)
                db.add(category)
                db.flush()
            for row in group["items"]:
                name, price, vegetarian = row[:3]
                existing = db.scalar(select(MenuItem).where(MenuItem.category_id == category.id, MenuItem.name == name))
                image_url = image_for(group["category"], name)
                if existing:
                    existing.image_url = image_url
                    continue
                item = MenuItem(category_id=category.id, name=name, price=price, vegetarian=vegetarian,
                                image_url=image_url,
                                description=row[3] if len(row) > 3 and isinstance(row[3], str) else None)
                db.add(item)
                db.flush()
                variants = row[4] if len(row) > 4 else []
                for variant_name, delta in variants:
                    db.add(MenuVariant(item_id=item.id, name=variant_name, price_delta=delta))
    print(f"Seeded {sum(len(group['items']) for group in data)} menu items in {len(data)} categories.")


if __name__ == "__main__":
    seed()
