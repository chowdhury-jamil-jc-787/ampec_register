"""Persist operator notifications in the same transaction as the schedule change."""

from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.domain.enums import UserRole
from app.domain.shift_enums import ShiftAuditEventType as Event
from app.models.schedule_notification import ScheduleNotification
from app.models.shift_assignment import ShiftAssignment
from app.models.shift_day_override import ShiftDayOverride
from app.models.user import User


def notify_schedule_change(
    db: Session,
    *,
    event: Event,
    target_id: int,
    metadata: dict,
    today: date,
) -> None:
    before, after = metadata.get("before"), metadata.get("after")
    if before is not None and before == after:
        return
    dates = {}
    if event in (Event.SHIFT_UPDATED, Event.SHIFT_DEACTIVATED):
        # One notice per affected operator even when several dates use this template.
        recurring = select(ShiftAssignment.user_id, ShiftAssignment.effective_from).where(
            ShiftAssignment.shift_id == target_id,
            ShiftAssignment.is_active.is_(True),
            or_(ShiftAssignment.effective_to.is_(None), ShiftAssignment.effective_to >= today),
        )
        overrides = select(ShiftDayOverride.user_id, ShiftDayOverride.override_date).where(
            ShiftDayOverride.shift_id == target_id,
            ShiftDayOverride.override_date >= today,
        )
        for uid, start in db.execute(recurring.union_all(overrides)):
            anchor = max(start, today)
            dates[uid] = min(dates.get(uid, anchor), anchor)
        message = "A shift on your roster changed. Check your upcoming schedule."
    elif "employee_user_id" in metadata:
        fields = after or metadata
        start = metadata.get("override_date") or fields["effective_from"]
        anchor = date.fromisoformat(start)
        if not metadata.get("override_date") and anchor < today:
            end = fields.get("effective_to")
            if not end or date.fromisoformat(end) >= today:
                anchor = today
        dates[metadata["employee_user_id"]] = anchor
        label = {
            Event.ASSIGNMENT_CREATED: "New shift assignment",
            Event.ASSIGNMENT_UPDATED: "Shift assignment updated",
            Event.ASSIGNMENT_DEACTIVATED: "Shift assignment deactivated",
            Event.ASSIGNMENT_DELETED: "Shift assignment removed",
            Event.OVERRIDE_CREATED: "Daily schedule changed",
            Event.OVERRIDE_UPDATED: "Daily schedule updated",
            Event.OVERRIDE_DELETED: "Daily override removed",
        }[event]
        message = f"{label} ({start}). Check your roster."
    else:
        return
    if dates:
        recipients = db.scalars(
            select(User.id).where(
                User.id.in_(list(dates)),
                User.is_active.is_(True),
                User.role == UserRole.OPERATOR.value,
            )
        )
        db.add_all(
            [
                ScheduleNotification(
                    user_id=uid, event_type=event.value, target_id=target_id, roster_date=dates[uid], message=message
                )
                for uid in recipients
            ]
        )
