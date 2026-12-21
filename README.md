# Ampec Register

**Deployment update** — Read [the release and setup guide](DEPLOYMENT_UPDATE.md) before upgrading. It covers the current permission rules and supersedes older workflow examples.

Professional FastAPI backend for Ampec employee time attendance and guest
visit monitoring.

## What this repository contains

- Employee/admin/operator JWT authentication
- Rotating refresh tokens with reuse detection
- Employee GPS-geofenced check-in and check-out
- Guest registration plus temporary guest tokens
- Guest GPS-geofenced check-in and check-out
- Server-side 200 m geofence enforcement
- Database-enforced protection against duplicate concurrent employee check-ins
- Audit events for attendance/security disputes
- Cursor pagination for large tables
- MySQL/MariaDB schema managed by Alembic
- Optional Redis-backed distributed rate limiting
- Structured request logging and request IDs
- cPanel Passenger compatibility
- GitHub Actions CI/CD over SSH + rsync
- Tests, linting, deployment and scaling documentation

## Architecture

```text
Flutter iOS / Android / Windows
              |
           HTTPS/JSON
              |
       Cloudflare / DNS
              |
        cPanel / Apache
              |
          Passenger
              |
        a2wsgi adapter
              |
           FastAPI
              |
      -------------------
      |                 |
    MySQL             Redis
 permanent data   cache/rate limit
```

The code is deliberately a **modular monolith**. Each feature is separated by
layer, but it remains one deployable application. That is easier to operate
than microservices and is appropriate until measured traffic proves otherwise.

See `docs/ARCHITECTURE.md` and `docs/SCALING.md` before making infrastructure
changes.

## Project structure

```text
app/
├── api/             HTTP routes and FastAPI dependencies
├── core/            config, JWT, middleware, logging, rate limiting
├── db/              SQLAlchemy base and session factory
├── domain/          enums/business vocabulary
├── models/          SQLAlchemy tables
├── repositories/    SQL queries / persistence operations
├── schemas/         Pydantic request/response models
├── services/        business rules and transactions
└── utils/           small shared utilities
```

A detailed file-by-file explanation is in `docs/FILE_MAP.md`.

## Local setup (Windows)

From `G:\ampec_register`:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
# Use a separate local .env for development. Never overwrite production credentials.
```

Edit `.env` and configure either MySQL or, for a temporary API-only smoke test,
set:

```text
DATABASE_URL=sqlite+pysqlite:///./ampec_register_dev.db
APP_ENV=development
GEOFENCE_ENABLED=false
JWT_SECRET_KEY=<at-least-32-character-development-secret>
TRUSTED_HOSTS=*
```

Run migrations:

```powershell
python -m alembic upgrade head
```

Create the first admin:

```powershell
python scripts/create_admin.py --employee-no ADMIN001 --username admin --full-name "Ampec Administrator"
```

Run locally:

```powershell
uvicorn main:app --reload
```

Open:

- `http://127.0.0.1:8000/`
- `http://127.0.0.1:8000/docs`
- `http://127.0.0.1:8000/health/live`
- `http://127.0.0.1:8000/health/ready`

## Production environment

The server must have a private `.env` at:

```text
/home/ampecportal/register.ampecportal.com/.env
```

At minimum configure:

```text
APP_ENV=production
DB_HOST=127.0.0.1
DB_PORT=3306
DB_NAME=<cpanel_mysql_database>
DB_USER=<cpanel_mysql_user>
DB_PASSWORD=<strong_password>
JWT_SECRET_KEY=<long_random_secret>
AMPEC_LATITUDE=<real_site_latitude>
AMPEC_LONGITUDE=<real_site_longitude>
GEOFENCE_RADIUS_METERS=30
MAX_GPS_ACCURACY_METERS=30
```

Generate a JWT secret:

```bash
python3.11 -c "import secrets; print(secrets.token_urlsafe(64))"
```

Protect `.env`:

```bash
chmod 600 ~/register.ampecportal.com/.env
```

Full cPanel instructions: `deploy/cpanel/README.md`.

## Database migrations

Create/update tables only through Alembic:

```bash
python -m alembic upgrade head
```

Create a new migration after changing models:

```bash
python -m alembic revision --autogenerate -m "describe change"
```

Review every generated migration before committing it.

## First admin

After migrations:

```bash
cd ~/register.ampecportal.com
source venv/bin/activate
python scripts/create_admin.py \
  --employee-no ADMIN001 \
  --username admin \
  --full-name "Ampec Administrator" \
  --email admin@example.com
```

The script asks for the password without displaying it.

## Main API routes

```text
POST  /api/v1/auth/login
POST  /api/v1/auth/refresh
POST  /api/v1/auth/logout
GET   /api/v1/auth/me

GET   /api/v1/attendance/status
POST  /api/v1/attendance/check-in
POST  /api/v1/attendance/check-out
GET   /api/v1/attendance/history

POST  /api/v1/guests/register
GET   /api/v1/guests/me
POST  /api/v1/guests/check-in
POST  /api/v1/guests/check-out

POST  /api/v1/admin/users
PATCH /api/v1/admin/users/{id}
GET   /api/v1/admin/users
GET   /api/v1/admin/attendance
GET   /api/v1/admin/guests
GET   /api/v1/admin/audit
```

See `docs/API.md` for payload examples.

## Quality checks

```bash
ruff check .
python -m compileall -q app scripts main.py passenger_wsgi.py
pytest
```

These run automatically before production deployment.

## CI/CD

A push to `master` performs:

```text
Checkout
  -> Python 3.11
  -> install dependencies
  -> Ruff
  -> compile
  -> pytest
  -> SSH to cPanel
  -> rsync source
  -> pip install
  -> Alembic migration
  -> Passenger restart
  -> public liveness smoke test
```

GitHub secrets are documented in `deploy/cpanel/README.md`.

## Scaling statement

This code is designed so a database can hold millions of registered users and
large attendance histories, but **one cPanel server is not a one-million-
concurrent-user platform**. Million-scale concurrency requires multiple native
ASGI application instances, a load balancer, Redis, and a scaled MySQL layer.
The repository keeps the HTTP application stateless so that migration is
possible without rewriting the business logic.

Read `docs/SCALING.md` for the exact scale path.
