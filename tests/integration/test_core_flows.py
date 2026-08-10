"""End-to-end API flow using SQLite; production uses the same service layer on MySQL."""

from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.main import app
from app.models.user import User


def test_employee_and_guest_core_flow() -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if db.query(User).filter(User.username == "integration-admin").first() is None:
            db.add(
                User(
                    employee_no="INTEGRATION-ADMIN",
                    username="integration-admin",
                    full_name="Integration Admin",
                    password_hash=hash_password("Integration-password-123"),
                    role="admin",
                    is_active=True,
                )
            )
            db.commit()

    client = TestClient(app)
    admin_login = client.post(
        "/api/v1/auth/login",
        json={"username": "integration-admin", "password": "Integration-password-123"},
    )
    assert admin_login.status_code == 200
    admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

    create_employee = client.post(
        "/api/v1/admin/users",
        headers=admin_headers,
        json={
            "employee_no": "INTEGRATION-E001",
            "username": "integration-employee",
            "full_name": "Integration Employee",
            "password": "Integration-password-456",
            "role": "employee",
        },
    )
    assert create_employee.status_code in {201, 409}

    employee_login = client.post(
        "/api/v1/auth/login",
        json={"username": "integration-employee", "password": "Integration-password-456"},
    )
    assert employee_login.status_code == 200
    employee_headers = {"Authorization": f"Bearer {employee_login.json()['access_token']}"}

    location = {"latitude": 0, "longitude": 0, "accuracy": 5}
    check_in = client.post("/api/v1/attendance/check-in", headers=employee_headers, json=location)
    assert check_in.status_code == 200
    assert check_in.json()["attendance"]["status"] == "checked_in"

    check_out = client.post("/api/v1/attendance/check-out", headers=employee_headers, json=location)
    assert check_out.status_code == 200
    assert check_out.json()["attendance"]["status"] == "checked_out"

    guest_register = client.post(
        "/api/v1/guests/register",
        json={"full_name": "Integration Guest", "company_name": "Test Company", "reason": "Test visit"},
    )
    assert guest_register.status_code == 200
    guest_headers = {"Authorization": f"Bearer {guest_register.json()['guest_token']}"}

    guest_in = client.post("/api/v1/guests/check-in", headers=guest_headers, json=location)
    assert guest_in.status_code == 200
    guest_out = client.post("/api/v1/guests/check-out", headers=guest_headers, json=location)
    assert guest_out.status_code == 200
