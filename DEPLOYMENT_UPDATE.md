# Ampec Register · Backend deployment update

This private package includes the original production configuration. Keep the ZIP and its contents outside the public web directory and source control. The backend has been tested locally. No server or live database was changed.

## Upgrade in cPanel

1. Back up the application, database, uploaded leave certificates and existing server configuration. Compare the included .env privately with the live copy before replacing any newer server settings. Never publish the ZIP or .env.
2. Test on a staging copy first. Stop writes during the upgrade. Extract the contents into the application root, alongside main.py. Keep the existing virtual environment and uploaded data. Preserve hidden files. The existing GitHub workflow deliberately excludes .env.
3. Run the following in the application's virtual environment. Confirm the database target privately before running Alembic. A pre-existing installation should normally report 0008_attendance_weekly_remarks before the upgrade. If the schema already exists but the database has no version marker, investigate before upgrading. Do not stamp an unverified database.

```bash
cd /home/ampecportal/register.ampecportal.com
source venv/bin/activate
chmod 600 .env
python -m pip install -r requirements.txt
python -m alembic current
python -m alembic upgrade head
python -m alembic current
python -c "from main import app; print('API import OK')"
mkdir -p tmp
touch tmp/restart.txt
```

4. Confirm the final revision is 0009_teams_and_notifications. Check the team list, roster and inbox using test accounts. Refresh login sessions so clients receive current grants.
5. Keep the live environment on the existing MySQL or MariaDB database. The application entry point uses the project's existing cPanel path. Check that path if using another server. For exact rollback, restore the matching application and database backups together. Downgrading 0009 drops team and inbox rows and leaves non-team employee grants in place.

## Account review before enabling scheduling

- Admin manages team links and monitors attendance and schedules. The old manual clock-out path returns 403. The system retains historical attendance.
- Employee represents a supervisor or team leader. Employees can schedule only active operators on their team. A shared operator can belong to more than one supervisor. Supervisors cannot add themselves to teams.
- Operator is the only attendance role. Operator roster, notifications and attendance use the authenticated account. Older clients must use the backend role and effective permissions for navigation. The legacy access_page string is unsuitable for authorization.
- Existing user roles, prior records and assignment owners are retained. Review accounts that still use employee for production workers. Reclassify the appropriate accounts as operator before assigning them to teams. Do not convert every employee. Resolve open sessions before deactivation or changing a role. Membership links are disabled when a user changes role or becomes inactive. Review existing shifts on reactivation.
- Migration 0009 adds the two team permission codes and grants employees teams.view, dashboard.view, attendance.view, shifts.view/manage, shift_assignments.view/manage, shift_overrides.view/manage and shift_roster.view. It preserves existing unrelated grants. Review existing roles before rollout because these defaults apply to every employee. No membership is guessed. Admin can adjust the employee permission set through the existing permissions API. A replacement must include every grant to retain.
- Weekly remark editing requires attendance.manage and a current team link. Leave details require leave.view. Leave approval and rejection retain separate permission checks. No new leave-decision grants are seeded.
- A supervisor cannot edit a shared shift template if any assignment or override references it outside their team. Use a separate template instead. Removing a team membership revokes the supervisor's access. It does not delete scheduled work or attendance history.

## API walkthrough

Use the access token in the Authorization bearer header. Paths below include the default /api/v1 prefix. IDs 2, 7 and 3 are examples for a supervisor, operator and shift.

| Who | Request | Result |
|---|---|---|
| Admin | GET /api/v1/admin/teams/supervisors | Eligible supervisors |
| Admin or authorized employee | GET /api/v1/admin/teams/operators?limit=25 | Eligible operators, filtered for employees |
| Admin | PUT /api/v1/admin/teams/memberships/2/7 | Create or reactivate a membership, no request body |
| Admin or authorized employee | GET /api/v1/admin/teams/memberships?supervisor_id=2 | Active links within scope |
| Admin | DELETE /api/v1/admin/teams/memberships/2/7 | Deactivate only this pair |
| Employee | POST /api/v1/admin/shifts | Create a reusable local-time shift |
| Employee | POST /api/v1/admin/shift-assignments | Assign repeat days to an operator |
| Employee | POST /api/v1/admin/shift-overrides | Change one date |
| Admin or authorized employee | GET /api/v1/admin/shift-roster?week_start=2026-12-21 | Weekly management view |
| Operator | GET /api/v1/shift-roster/me | Personal Sydney week, Monday through Sunday |
| Operator | GET /api/v1/notifications?unread_only=true&limit=20 | Inbox with unread_count and next_cursor |
| Operator | PUT /api/v1/notifications/45/read | Mark the operator's own notification read |
| Operator | GET /api/v1/attendance/status | Open attendance session or availability |

For example, an employee can create a shift with this body.

```json
{"start_time":"08:00:00","end_time":"16:00:00","break_minutes":30}
```

Use its returned ID in the assignment request. Choose at least one workday for a working shift.

```json
{"user_id":7,"shift_id":3,"effective_from":"2026-12-21","monday_on":true,"tuesday_on":true,"wednesday_on":true,"thursday_on":true,"friday_on":true}
```

The Operator receives a stored in-app notice. Open the roster using the notice's roster_date as the week_start query parameter. Dates are examples. The server uses the actual business date and time for attendance. Paginate teams and inbox lists by sending next_cursor as cursor. Shift management lists retain their original cursor_id format.

## Attendance, leave and GPS

The schedule uses approved leave first, then daily overrides, recurring workdays and finally Off. An approved leave day can retain underlying shift information. Use the final status for display. Read timezone, scheduled_days and is_overnight from the roster. An operator without assignments still gets seven days.

The default clock-in window opens 15 minutes before the shift and closes at its end. EARLY_CLOCK_IN_MINUTES can override it. An overnight session retains its scheduled finish across midnight. A later shift edit does not block clock-out. The reporting week remains Wednesday to Tuesday.

The included .env already sets both location limits to 30 m. Its coordinates were retained because an exact building-centre pin was unavailable. Set AMPEC_LATITUDE and AMPEC_LONGITUDE to a verified pin and restart Passenger if necessary. GPS accuracy describes uncertainty and is separate from distance. A fix reporting ±57 m fails the accuracy check even inside the radius. The short prompt is “Location accuracy must be within 30m.”

The mobile client should acquire a fresh high-accuracy fix for each check-in and check-out. Send latitude, longitude, accuracy in metres and an optional captured_at timestamp with UTC offset from the device fix. With geofencing enabled, timestamped fixes older than 60 seconds or more than 15 seconds ahead are rejected. Older clients without timestamps remain compatible. The server cannot force the phone to refresh GPS.

## Verification and remaining client work

The 474-test suite passed locally with the packaged requirements on Python 3.12 and isolated SQLite. This includes updated expectations for former admin clock-outs, management access and team-based scheduling. Migration testing covered existing accounts, a new database, upgrade, downgrade and re-upgrade, schema comparison and an assignment-to-inbox round trip. MySQL and MariaDB DDL compilation was checked. No live MySQL, cPanel, phone or on-site test was performed.

The upload contained backend files only. The dashboard screens, GPS refresh on the phone, inbox polling, deep links and native push delivery require client integration. Notifications are persisted in the database with the schedule transaction. No push credentials or external messaging service are used.

Run tests in a disposable development copy using a separate test environment. Never run a test suite against production data.
