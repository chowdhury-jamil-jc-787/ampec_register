# API examples

Base URL:

```text
https://register.ampecportal.com/api/v1
```

## Employee login

`POST /auth/login`

```json
{
  "username": "employee01",
  "password": "example-password"
}
```

Response contains `access_token`, `refresh_token`, expiry values and user data.
Send the access token as:

```text
Authorization: Bearer <access_token>
```

## Attendance check-in

`POST /attendance/check-in`

```json
{
  "latitude": -33.8001,
  "longitude": 151.2001,
  "accuracy": 8.5
}
```

The backend recalculates the distance from the configured Ampec coordinates.
Requests outside the configured radius are rejected.

## Attendance status

`GET /attendance/status`

Returns whether an active attendance session exists and, when checked in, the
active attendance row.

## Attendance history

`GET /attendance/history?limit=50`

If the response contains `next_cursor`, request the next page with:

```text
GET /attendance/history?limit=50&cursor=<next_cursor>
```

This is cursor pagination; it does not become slower just because the user has
a large history.

## Guest registration

`POST /guests/register`

```json
{
  "full_name": "John Smith",
  "company_name": "Honeywell",
  "reason": "Supplier meeting",
  "host_name": "Ampec Production"
}
```

The response returns a temporary `guest_token`. Send it as a Bearer token for
`/guests/me`, `/guests/check-in` and `/guests/check-out`.

## Admin create user

`POST /admin/users`

```json
{
  "employee_no": "EMP001",
  "username": "employee01",
  "email": "employee01@example.com",
  "full_name": "Employee One",
  "password": "long-initial-password",
  "role": "employee"
}
```

Requires an admin access token.

## Monitoring

Admin and operator roles can read:

```text
GET /admin/attendance
GET /admin/guests
```

Only admins can manage users or read audit events.

## Errors

Expected application errors use a consistent structure:

```json
{
  "error": {
    "code": "outside_geofence",
    "message": "You must be on-site to perform this action",
    "details": {
      "distance_meters": 542.21,
      "allowed_radius_meters": 200
    }
  },
  "request_id": "..."
}
```

The `X-Request-ID` response header can be used to correlate client reports with
server logs.
