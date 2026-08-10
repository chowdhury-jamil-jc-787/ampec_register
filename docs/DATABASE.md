# Database design

## Tables

- `users`: login identities and roles.
- `attendance`: permanent employee attendance history.
- `active_attendance`: one current attendance pointer per employee.
- `guest_visits`: guest registration/check-in/check-out lifecycle.
- `refresh_tokens`: rotating refresh-token hashes/state.
- `audit_events`: security and attendance evidence.

## Why `active_attendance` exists

Checking `attendance WHERE status='checked_in'` in Python is not enough under
concurrency. Two requests can both read "none" before either inserts.

`active_attendance.user_id` is a PRIMARY KEY. MySQL therefore rejects the
second concurrent insert for the same employee. This is a database guarantee.

## Important indexes

Examples:

```text
attendance(user_id, id)
attendance(status, check_in_at)
guest_visits(status, id)
refresh_tokens(user_id, family_id)
audit_events(event_type, created_at, id)
```

These match the actual filtering and cursor-sort patterns used by repositories.

## Migrations

Never manually modify production tables for application schema changes. Add an
Alembic revision and deploy it through CI/CD.

For large future tables, use additive/expand-contract migrations so old and
new application versions can overlap during rolling deployment.
