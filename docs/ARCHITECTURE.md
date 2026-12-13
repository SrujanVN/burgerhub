# Burger Hub architecture

## Runtime boundaries

The React/Vite app is a static customer and owner UI. FastAPI owns menu availability, order validation, money arithmetic, order snapshots, status transitions, and all database writes. PostgreSQL is the production datastore. SQLite is only a local convenience. Alembic owns deployed schema changes.

The menu browser reads `GET /api/menu`; it does not contain the product catalog. Checkout sends item and variant identifiers plus quantities. The API resolves current server prices and creates immutable order-item snapshots in one database transaction. The only currently enabled payment choices are cash on pickup and, after delivery is enabled, cash on delivery. A payment is recorded as pending; no gateway success is simulated.

Owner endpoints require a configured `ADMIN_API_KEY` and use constant-time comparison. This is an initial deployment gate for a single trusted owner, not the planned multi-user login and role-permission system. Leave the key unset until a strong secret is configured; owner routes then return `503`.

## Data domains

- Identity and authorization: users, roles, permissions, role-permission links, addresses, favourites.
- Catalog: categories, items, variants, availability and image keys.
- Orders: order header, price snapshots, payment state and append-only status events.
- Inventory: ingredients, recipe lines, batches, movements, suppliers, supplier-item pricing, purchase orders and lines.
- Sales reconciliation: external channel sales and settlement records, kept separate from website order value.
- Customer feedback: reviews, image storage keys and helpful votes.
- Operations: notifications, restaurant settings and audit log.

Recipe quantities, opening stock, supplier prices, tax rate, delivery rules, location, hours, and platform settlement data are owner inputs. Until those are configured, the app does not calculate ingredient usage, settlement revenue, profitability, or forecasts.

## Menu artwork

Small category image crops are derived from the supplied menu artwork and served by the frontend at `/images/`. They are category illustrations, not verified photographs for every individual SKU. Categories without a suitable crop use the editorial illustration treatment.
