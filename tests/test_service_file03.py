from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from app.main import app
from app.core.config import settings
from app.core.security import create_access_token
from app.core.exceptions import AppError
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.models import (
    User,
    Attendance,
    ActiveAttendance,
    AuditEvent,
    ShiftAssignment,
    ShiftDayOverride,
    Shift,
    LeaveRequest,
    LeaveRequestDate,
)
from app.services import attendance as a
from app.schemas.attendance import LocationPayload
from app.services.audit import AuditContext

D = date(2026, 12, 21)
tz = ZoneInfo("Australia/Sydney")


def utc(day, t, fold=0):
    return (
        datetime.combine(day, time.fromisoformat(t), tz)
        .replace(fold=fold)
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )


loc = LocationPayload(latitude=-33.88, longitude=151.04, accuracy=8.0)
ctx = AuditContext(None, None, None)


@pytest.fixture
def env(monkeypatch):
    assert engine.dialect.name == "sqlite" and engine.url.database == ":memory:"
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        for i, role in enumerate(["admin", "employee", "operator", "operator", "operator"], 1):
            db.add(
                User(
                    id=i,
                    username="u" + str(i),
                    employee_no=str(i),
                    full_name="User " + str(i),
                    role=role,
                    password_hash="unused",
                    is_active=i != 5,
                )
            )
        db.commit()

        def clock(t, day=D):
            monkeypatch.setattr(a, "utc_now", lambda: utc(day, t))

        clock("06:00")
        yield db, clock
    Base.metadata.drop_all(engine)


def shift(db, start="06:00", end="14:00", active=True):
    s = Shift(start_time=time.fromisoformat(start), end_time=time.fromisoformat(end), name="test", is_active=active)
    db.add(s)
    db.flush()
    return s


def assign(db, start="06:00", end="14:00", day=D, uid=3, on=True, active=True, shift_active=True):
    s = shift(db, start, end, shift_active)
    r = ShiftAssignment(
        user_id=uid,
        shift_id=s.id,
        effective_from=day,
        effective_to=day,
        is_active=active,
        **{day.strftime("%A").lower() + "_on": on},
    )
    db.add(r)
    db.commit()
    return r


def override(db, kind="off", day=D):
    s = None if kind == "off" else shift(db, "12:00", "20:00").id
    db.add(ShiftDayOverride(override_date=day, user_id=3, override_type=kind, shift_id=s))
    db.commit()


def leave(db, status, day=D):
    r = LeaveRequest(
        user_id=3, start_date=day, end_date=day, total_days=1, status=status, submitted_at=utc(day, "04:00")
    )
    db.add(r)
    db.flush()
    db.add(LeaveRequestDate(leave_request_id=r.id, leave_date=day))
    db.commit()


def action(db, uid=3, out=False):
    return (a.check_out if out else a.check_in)(db, user=db.get(User, uid), location=loc, context=ctx)[0]


def denied(db, code, **kw):
    with pytest.raises(AppError) as e:
        action(db, **kw)
    assert e.value.code == code


@pytest.mark.parametrize(
    "t,why",
    [
        ("05:44:59", "too_early_to_clock_in"),
        ("05:45", None),
        ("05:59:59", None),
        ("06:00", None),
        ("13:59:59", None),
        ("14:00", None),
        ("14:10", None),
        ("14:15:00", None),
        ("14:15:00.000001", "shift_ended"),
        ("14:16", "shift_ended"),
        ("15:15", "shift_ended"),
    ],
)
def test_boundary(env, t, why):
    db, clock = env
    assign(db)
    clock(t)
    if why:
        denied(db, why)
        assert not db.query(Attendance).count() and not db.query(AuditEvent).count()
    else:
        assert action(db).check_in_at == utc(D, t)
        meta = db.scalar(select(AuditEvent)).metadata_json
        assert meta["shift_id"] == 1 and meta["roster_date"] == str(D)


@pytest.mark.parametrize(
    "options",
    [
        {},
        dict(uid=4),
        dict(on=False),
        dict(active=False),
        dict(shift_active=False),
        dict(day=D - timedelta(days=1)),
        dict(day=D + timedelta(days=1)),
        dict(start="06:00", end="06:00"),
    ],
)
def test_denials(env, options):
    db, clock = env
    if options:
        assign(db, **options)
    denied(db, "no_scheduled_shift")


@pytest.mark.parametrize("status", ["pending", "rejected", "approved", "cancelled"])
def test_leave(env, status):
    db, clock = env
    assign(db)
    override(db, "on")
    leave(db, status)
    clock("13:00")
    if status == "approved":
        denied(db, "approved_leave")
    else:
        assert action(db)


@pytest.mark.parametrize("kind", ["on", "shift_change", "off"])
def test_override(env, kind):
    db, clock = env
    if kind != "on":
        assign(db)
    override(db, kind)
    if kind == "off":
        denied(db, "no_scheduled_shift")
    else:
        denied(db, "too_early_to_clock_in")
        clock("11:45")
        assert action(db)


@pytest.mark.parametrize("uid", [1, 2, 5])
@pytest.mark.parametrize("out", [False, True])
def test_denied_role(env, uid, out):
    db, _ = env
    denied(db, "inactive_user" if uid == 5 else "insufficient_permissions", uid=uid, out=out)


def test_role_refreshed(env):
    db, _ = env
    assign(db)
    u = db.get(User, 3)
    db.execute(update(User).where(User.id == 3).values(role="employee").execution_options(synchronize_session=False))
    db.commit()
    assert u.role == "operator"
    denied(db, "insufficient_permissions")


def test_edit_late_out(env):
    db, clock = env
    assign(db)
    action(db)
    denied(db, "already_checked_in")
    override(db)
    clock("16:00")
    assert action(db, out=True).status == "checked_out"
    denied(db, "no_scheduled_shift")


@pytest.mark.parametrize(
    "start,end,when,after",
    [("22:00", "06:00", "23:10", "03:00"), ("00:00", "08:00", "23:45", "00:01"), ("00:05", "08:05", "23:50", "08:05")],
)
def test_midnight(env, start, end, when, after):
    db, clock = env
    day = D if start == "22:00" else D + timedelta(days=1)
    assign(db, start, end, day=day)
    clock(when)
    id = action(db).id
    clock(after, D + timedelta(days=1))
    assert a.get_active_attendance(db, 3).id == id
    hist = a.get_attendance_day(db, user_id=3, attendance_date=D)
    assert hist["currently_checked_in"] and hist["total_worked_seconds"] > 0
    if after != "08:05":
        denied(db, "already_checked_in")
    override(db, day=day)
    assert a.get_active_attendance(db, 3).id == id
    assert action(db, out=True).id == id


def test_late_arrival_overnight(env):
    db, clock = env
    assign(db, "22:00", "06:00", day=D - timedelta(days=1))
    clock("05:59")
    assert action(db)


def test_old_rollover(env):
    db, clock = env
    assign(db)
    id = action(db).id
    clock("07:00", D + timedelta(days=1))
    denied(db, "no_scheduled_shift")
    assert db.get(ActiveAttendance, 3).attendance_id == id and db.get(Attendance, id).status == "checked_in"
    assert a.get_active_attendance(db, 3) is None
    assign(db, day=D + timedelta(days=1))
    action(db)
    assert db.get(Attendance, id).status == "missing_clock_out" and db.get(Attendance, id).check_out_at is None
    hist = a.get_attendance_history(db, user_id=3, limit=1)
    assert hist["has_more"] and hist["next_before_date"] == D + timedelta(days=1)


@pytest.mark.parametrize("day,hrs", [(date(2026, 10, 3), 7), (date(2026, 4, 4), 9)])
def test_dst(env, day, hrs):
    db, clock = env
    assign(db, "22:00", "06:00", day=day)
    clock("22:00", day)
    action(db)
    clock("06:00", day + timedelta(days=1))
    assert a.get_active_attendance(db, 3)
    action(db, out=True)
    assert a.get_attendance_day(db, user_id=3, attendance_date=day)["total_worked_seconds"] == hrs * 3600


def test_geofence(env, monkeypatch):
    db, clock = env
    assign(db)
    monkeypatch.setattr(settings, "geofence_enabled", True)
    monkeypatch.setattr(settings, "ampec_latitude", -33.88)
    monkeypatch.setattr(settings, "ampec_longitude", 151.04)
    monkeypatch.setattr(settings, "max_gps_accuracy_meters", 5)
    denied(db, "gps_accuracy_too_low")
    monkeypatch.setattr(settings, "max_gps_accuracy_meters", 30)
    assert action(db)


def test_api(env):
    db, clock = env
    h = {"Authorization": "Bearer " + create_access_token(3, "operator")[0]}
    with TestClient(app) as client:

        def punch():
            return client.post("/api/v1/attendance/check-in", headers=h, json=loc.model_dump())

        assert punch().json()["error"]["code"] == "no_scheduled_shift"
        assign(db)
        clock("05:44")
        denial = punch()
        assert denial.status_code == 403 and denial.json()["error"]["details"]["earliest_clock_in"].endswith(
            "05:45:00+11:00"
        )
        clock("05:45")
        assert punch().status_code == 200
        assert punch().status_code == 409
        clock("15:00")
        assert client.post("/api/v1/attendance/check-out", headers=h, json=loc.model_dump()).status_code == 200


@pytest.mark.parametrize(
    "early,too_early,valid",
    [(0, "05:59:59", "06:00"), (5, "05:54:59", "05:55"), (15, "05:44:59", "05:45"), (20, "05:39:59", "05:40")],
)
def test_env_and_attendance(env, monkeypatch, early, too_early, valid):
    from app.core.config import Settings

    db, clock = env
    monkeypatch.setenv("EARLY_CLOCK_IN_MINUTES", str(early))
    monkeypatch.setattr(a, "settings", Settings(_env_file=None))
    assign(db)
    clock(too_early)
    denied(db, "too_early_to_clock_in")
    clock(valid)
    assert action(db).check_in_at == utc(D, valid)


@pytest.mark.parametrize(
    "start,end,day_shift,at,after", [("22:00", "06:00", 0, "21:55", "05:59"), ("00:00", "08:00", 1, "23:55", "07:00")]
)
def test_status_endpoint_overnight(env, monkeypatch, start, end, day_shift, at, after):
    db, clock = env
    monkeypatch.setattr(settings, "early_clock_in_minutes", 5)
    # Fixed historic shifts ensure the route never compares against the host calendar.
    day = date(2025, 1, 20)
    assign(db, start, end, day=day + timedelta(days=day_shift))
    h = {"Authorization": "Bearer " + create_access_token(3, "operator")[0]}
    with TestClient(app) as client:

        def get_status():
            return client.get("/api/v1/attendance/status", headers=h).json()

        def punch(verb):
            return client.post("/api/v1/attendance/" + verb, headers=h, json=loc.model_dump())

        clock(at, day)
        r = punch("check-in")
        assert r.status_code == 200
        clock(after, day + timedelta(days=1))
        status = get_status()
        assert status["checked_in"] and status["active_attendance"]["id"] == r.json()["attendance"]["id"]
        assert punch("check-out").status_code == 200
        assert get_status() == {"checked_in": False, "active_attendance": None}


@pytest.mark.parametrize(
    "late,at,allowed",
    [(0, "16:59:59", True), (0, "17:00", False), (5, "17:05", True), (5, "17:05:01", False)],
)
def test_custom_grace(env, monkeypatch, late, at, allowed):
    db, clock = env
    monkeypatch.setattr(settings, "late_clock_in_minutes", late)
    assign(db, "09:00", "17:00")
    clock(at)
    if allowed:
        assert action(db).check_in_at == utc(D, at)
    else:
        denied(db, "shift_ended")


@pytest.mark.parametrize("kind", ["on", "shift_change"])
def test_grace_uses_overridden_finish(env, kind):
    db, clock = env
    assign(db)
    override(db, kind)
    clock("20:15")
    assert action(db).check_in_at == utc(D, "20:15")
    meta = db.scalar(select(AuditEvent)).metadata_json
    assert meta["override_id"] is not None
    assert datetime.fromisoformat(meta["scheduled_end_utc"]) == utc(D, "20:00").replace(tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "start,end,days,at",
    [
        ("22:00", "06:00", 1, "06:15"),
        ("17:00", "23:55", 1, "00:10"),
        ("23:55", "23:50", 2, "00:05"),
    ],
)
def test_late_across_midnight(env, start, end, days, at):
    db, clock = env
    assign(db, start, end)
    day = D + timedelta(days=days)
    clock(at, day)
    assert action(db).check_in_at == utc(day, at)
    assert db.scalar(select(AuditEvent)).metadata_json["roster_date"] == str(D)
    assert action(db, out=True).status == "checked_out"
    clock(at + ":01", day)
    denied(db, "no_scheduled_shift")


@pytest.mark.parametrize("at", ["06:03", "06:10"])
def test_next_shift_precedes_grace(env, at):
    db, clock = env
    assign(db, "22:00", "06:00", day=D - timedelta(days=1))
    current = assign(db, "06:10", "14:10")
    clock(at)
    action(db)
    assert db.scalar(select(AuditEvent)).metadata_json["assignment_id"] == current.id


def test_grace_cannot_override_approved_leave(env):
    db, clock = env
    assign(db, "22:00", "06:00", day=D - timedelta(days=1))
    leave(db, "approved")
    clock("06:05")
    denied(db, "approved_leave")


def test_api_late_clock_in_with_site_checks(env, monkeypatch):
    db, clock = env
    assign(db, "09:00", "17:00")
    monkeypatch.setattr(settings, "geofence_enabled", True)
    headers = {"Authorization": "Bearer " + create_access_token(3, "operator")[0]}
    fix = {"latitude": settings.ampec_latitude, "longitude": settings.ampec_longitude, "accuracy": 8}
    url = "/api/v1/attendance/check-in"
    with TestClient(app) as client:
        clock("17:10")
        far = dict(fix, latitude=fix["latitude"] + 0.00024)
        assert client.post(url, headers=headers, json=far).json()["error"]["code"] == "outside_geofence"
        clock("17:15")
        assert client.post(url, headers=headers, json=fix).status_code == 200
        assert client.post(url, headers=headers, json=fix).status_code == 409
        clock("17:16")
        denial = client.post(url, headers=headers, json=fix)
        assert denial.status_code == 403 and denial.json()["error"]["code"] == "shift_ended"
        clock("19:00")
        assert client.post("/api/v1/attendance/check-out", headers=headers, json=fix).status_code == 200
