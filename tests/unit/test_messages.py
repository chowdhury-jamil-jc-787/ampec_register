from datetime import datetime
from zoneinfo import ZoneInfo

import app.services.messages as messages


def test_friday_checkout_message(monkeypatch) -> None:
    monkeypatch.setattr(
        messages,
        "business_now",
        lambda: datetime(2026, 8, 14, 17, 0, tzinfo=ZoneInfo("Australia/Sydney")),
    )
    assert "weekend" in messages.employee_outro_message("Jamil", "check_out").lower()


def test_guest_messages() -> None:
    assert "Welcome to Ampec" in messages.guest_outro_message("check_in")
    assert "Thank you" in messages.guest_outro_message("check_out")
