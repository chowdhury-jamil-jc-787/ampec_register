# Architecture

## Design goals

1. Easy for another developer to understand.
2. Business rules testable without HTTP code.
3. MySQL-friendly queries and indexes.
4. Stateless API workers so horizontal scaling remains possible.
5. Security decisions performed on the server, never trusted from Flutter.
6. Small, replaceable modules instead of one very large `main.py`.

## Request flow

Example employee check-in:

```text
Flutter
  -> POST /api/v1/attendance/check-in
  -> RequestContextMiddleware adds request_id
  -> JWT dependency validates access token
  -> Pydantic validates GPS payload
  -> Attendance service validates geofence
  -> User row is locked
  -> active_attendance is checked
  -> attendance row is inserted
  -> active_attendance pointer is inserted
  -> audit event is inserted
  -> one database commit
  -> response returned
```

## Why repositories and services are separate

**Repository:** how data is read/written.

**Service:** why/when data may be read/written.

This means a query can be optimized without rewriting HTTP routes, and a
business rule can be tested without copying SQL across endpoints.

## Concurrency-safe attendance

MySQL does not provide a convenient partial unique constraint such as "only one
row where status=checked_in". `active_attendance` solves that cleanly:

```text
active_attendance
user_id (PRIMARY KEY) -> attendance_id (UNIQUE)
```

Two simultaneous check-in requests for one employee cannot both insert the
same primary key. The database is the final concurrency guard, not a Python
`if` statement.

## Authentication

- Access JWT: short lifetime, no database lookup for token state beyond loading
  the current active user.
- Refresh JWT: longer lifetime and stored as a SHA-256 hash.
- Refresh tokens rotate on every use.
- Reuse of an already rotated token revokes the token family.
- Passwords use the Argon2 via `argon2-cffi`.

## Data ownership

- Flutter owns UI state, permissions and obtaining GPS coordinates.
- FastAPI owns authentication, authorization, geofence decisions and
  attendance/guest state transitions.
- MySQL owns durable data and concurrency constraints.
- Redis, when enabled, owns distributed ephemeral rate-limit counters.

## Time

All database timestamps are UTC. Human-facing weekday logic converts the
current time using `Australia/Sydney`, so daylight saving is handled by the
IANA timezone database instead of hard-coded offsets.
