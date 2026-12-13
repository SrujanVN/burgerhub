# The Burger Hub

Restaurant ordering and operations platform. This repository starts with a customer ordering slice and a PostgreSQL-backed operations foundation.

## Architecture

- `frontend/`: React, TypeScript, Vite customer experience and admin shell.
- `backend/`: FastAPI API, SQLAlchemy models, Alembic migrations, and menu seed.
- PostgreSQL is the durable datastore. SQLite is supported for local smoke runs.

## Development

Backend (Python 3.11+):

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:DATABASE_URL = "sqlite:///./burgerhub.db"
python -m app.seed
uvicorn app.main:app --reload
```

Frontend (Node 20+):

```powershell
cd frontend
npm install
npm run dev
```

Set `VITE_API_URL` if the API is not at `http://localhost:8000`. The menu seed is sourced from the supplied 19-page menu PDF. Descriptions that were truncated in the artwork are shortened or omitted; the owner should verify the extracted menu before enabling live ordering. No inventory recipe or opening stock quantities are assumed.

Customer sign-in is intentionally not shown in the storefront; customers use guest checkout. The API account endpoints remain available for a future opt-in customer account experience. Owner access is available at `/admin` with `ADMIN_API_KEY`.

For production, configure `ORDER_TAX_RATE` as a fraction (for example `0.05` for 5%), `DELIVERY_ENABLED`, `ADMIN_API_KEY`, `AUTH_SECRET`, CORS origins, and PostgreSQL in the backend environment. Apply migrations before seeding production menu data.

## Current scope

- Public menu browsing, category filtering, search, cart, and order submission with cash-on-pickup/delivery methods.
- Persistent menu, order, and inventory-related schema foundation.
- Admin overview and order queue API/UI shell.
- Manual sales, recipe configuration, verified stock deduction, platform imports, and settlement reconciliation are present. Payment gateway processing, production account security review, granular staff authorization, deployment, and production monitoring remain follow-up work.

## Configuration

See `backend/.env.example`. Never commit production credentials. Run Alembic migrations with `alembic upgrade head` before deploying.
