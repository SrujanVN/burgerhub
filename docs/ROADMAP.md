# Implementation roadmap

## Foundation — complete in this increment

- React + TypeScript + Vite customer storefront with the Burger Hub light editorial system.
- FastAPI + SQLAlchemy + PostgreSQL-ready schema and Alembic migration path.
- Menu seed from the provided 19-page PDF: 134 items across 21 categories; visible prices, category names, burger flavour choices and portion variants are included.
- Search, category and vegetarian filters, persistent cart, server-priced cash-on-pickup checkout, order number, status lookup, and guarded owner order queue.
- Core operational models for roles, addresses, payments, status events, recipes, inventory, suppliers, purchases, external sales, settlements, reviews, moderation data, and audit records.
- Optional customer account API with salted scrypt password hashes, expiring bearer tokens, linked checkout, order history, address book, and favorites. Customer sign-in is intentionally hidden from the storefront; guest checkout is the customer flow.
- Business contact section with owner-provided hours and links, Google Maps phone/address, Google review summary/link, Instagram, YouTube, Swiggy, and EasyDiner.
- Owner dashboard for queue transitions, menu and availability edits, ingredient batches/recipes, suppliers/purchases, manual/CSV sales, settlement reconciliation, daily close exports, and review moderation.
- Route-level checks for catalog filtering, server price snapshots, disabled checkout paths, and admin authorization.

## Remaining — customer ordering completion

- Keep customer accounts hidden unless the owner later asks to enable customer sign-in.
- Add customizations/add-ons, allergen data and item-level photography after owner verification.
- Add order cancellation/refund policy and duplicate-submit protection.
- Add email/SMS notification provider only after credentials and consent requirements are provided.

## Remaining — admin and operations

- Replace the shared owner API key with staff accounts, role permissions, rate limits, audit identities, and CSRF protections.
- Add validated image upload, allergen/customization data, and kitchen display workflow.

## Next — sales and reporting

- Add detailed channel/product/category reports and inventory/purchase reports with CSV/PDF exports.
- Add analytics only from stored sales. Forecasting remains labeled as an estimate and waits for sufficient history.

## Release readiness

- PostgreSQL production deployment, backups, secret management, HTTPS, object storage, monitoring and error reporting.
- Automated API, database, order lifecycle, inventory idempotency, authorization, accessibility, and responsive-browser coverage.
- Owner review of every extracted name/price and configuration of address, hours, tax, delivery availability, allergens, recipes, stock, suppliers, channels, and settlement rules.

## External integration decisions

- Swiggy/Zomato APIs are not assumed available. Start with documented CSV imports and manual reconciliation; use APIs only with authorized credentials and platform approval.
- Online payments remain disabled until a provider is selected and server-side webhook/signature verification is implemented.
- Production object storage remains an adapter point; no cloud account or credentials are assumed.
