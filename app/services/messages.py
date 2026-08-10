"""Human-friendly outro messages kept separate from attendance persistence."""

from app.core.time import business_now


def employee_outro_message(full_name: str, action: str) -> str:
    now = business_now()
    if action == "check_in":
        return f"Good morning {full_name}, please have a good day!"
    if now.weekday() == 4:  # Friday in Python's Monday=0 convention.
        return "Thank you for today! Have a good weekend!"
    return "Thank you for today! See you tomorrow."


def guest_outro_message(action: str) -> str:
    if action == "check_in":
        return "Welcome to Ampec, have a wonderful tour!"
    return "Thank you for visiting our assembly line, hope to see you again!"
