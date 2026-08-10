# File map

This document answers: **which file is used for what?**

## Entry points

| File | Purpose |
|---|---|
| `main.py` | Small ASGI entry point used by Uvicorn. Imports `app.main:app`. |
| `passenger_wsgi.py` | cPanel Passenger compatibility entry point. Switches to the project venv and adapts FastAPI ASGI to WSGI. |
| `app/main.py` | Builds the FastAPI app, middleware, exception handlers and routers. |

## API layer

| File/folder | Purpose |
|---|---|
| `app/api/deps.py` | Shared dependencies: database session, JWT user authentication, guest authentication, roles and page-size limits. |
| `app/api/health.py` | Root, liveness and database readiness endpoints. |
| `app/api/v1/router.py` | Registers all v1 feature routers. |
| `app/api/v1/endpoints/auth.py` | Login, token refresh, logout and current user. |
| `app/api/v1/endpoints/attendance.py` | Employee status, check-in, check-out and history. |
| `app/api/v1/endpoints/guests.py` | Guest registration and guest visit actions. |
| `app/api/v1/endpoints/admin.py` | Admin user management and operator/admin monitoring queries. |
| `app/api/v1/endpoints/audit.py` | Admin audit history. |

**Rule:** endpoint files should stay thin. They validate HTTP input, call a
service, and serialize the result. Business rules do not belong here.

## Core layer

| File | Purpose |
|---|---|
| `app/core/config.py` | Typed environment settings. All secrets/config enter the app here. |
| `app/core/security.py` | Argon2 password hashing, JWT creation/validation, refresh-token hashing. |
| `app/core/exceptions.py` | Reusable business exception and consistent error response shape. |
| `app/core/logging.py` | Structured JSON logging. |
| `app/core/middleware.py` | Fast ASGI request ID + request timing middleware. |
| `app/core/rate_limit.py` | Redis distributed rate limiting with development fallback. |
| `app/core/time.py` | UTC storage and Australia/Sydney business time helpers. |

## Domain layer

| File | Purpose |
|---|---|
| `app/domain/enums.py` | Roles, token types, attendance states, guest states and audit event names. |

## Database layer

| File | Purpose |
|---|---|
| `app/db/base.py` | SQLAlchemy declarative base and constraint naming convention. |
| `app/db/session.py` | MySQL engine, connection pool and request-scoped Session. |
| `app/db/model_mixins.py` | Reusable BIGINT ID and timestamp model columns. |
| `alembic/` | Versioned database migrations. |

## Models

| File | Table / responsibility |
|---|---|
| `app/models/user.py` | `users` - employees, operators and admins. |
| `app/models/attendance.py` | `attendance` - historical check-in/check-out rows. |
| `app/models/active_attendance.py` | `active_attendance` - concurrency-safe one-open-session pointer per employee. |
| `app/models/guest_visit.py` | `guest_visits` - guest registration and visit lifecycle. |
| `app/models/refresh_token.py` | `refresh_tokens` - rotating refresh token state; stores hashes only. |
| `app/models/audit_event.py` | `audit_events` - security/attendance evidence. |

## Repositories

Repositories contain SQLAlchemy queries and persistence operations. They do
**not** know about HTTP requests or FastAPI.

- `repositories/users.py`
- `repositories/attendance.py`
- `repositories/guests.py`
- `repositories/tokens.py`
- `repositories/audit.py`

## Services

Services contain business rules and transaction boundaries.

| File | Purpose |
|---|---|
| `services/auth.py` | Login, refresh rotation/reuse detection, logout. |
| `services/attendance.py` | Geofenced check-in/check-out and concurrency guarantees. |
| `services/guests.py` | Guest token/visit state machine. |
| `services/admin.py` | Admin user create/update rules. |
| `services/geofence.py` | Haversine distance and location-quality validation. |
| `services/audit.py` | Creates audit events from request context. |
| `services/messages.py` | Monday-Friday employee and guest outro messages. |

## Schemas

`app/schemas/` contains only request/response contracts. Database models are
never accepted directly from a client.

## Utilities

| File | Purpose |
|---|---|
| `utils/client_ip.py` | Safe client IP extraction with explicit trusted-proxy setting. |
| `utils/pagination.py` | Opaque cursor encode/decode for large-table pagination. |

## Scripts

| File | Purpose |
|---|---|
| `scripts/create_admin.py` | One-time first-admin bootstrap. |
| `scripts/cleanup_refresh_tokens.py` | Batch cleanup for expired/revoked refresh token rows. |

## Tests and deployment

| Path | Purpose |
|---|---|
| `tests/unit/` | Fast tests for pure business/security helpers. |
| `tests/smoke/` | App-level smoke tests. |
| `.github/workflows/deploy.yml` | CI + production deployment. |
| `deploy/cpanel/README.md` | Exact current cPanel deployment instructions. |
