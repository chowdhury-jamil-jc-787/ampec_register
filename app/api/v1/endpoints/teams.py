"""Team membership administration and supervisor-scoped operator selection."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DBSession, PageLimit, require_permission
from app.core.exceptions import AppError
from app.domain.enums import AuditEventType, PermissionCode, UserRole
from app.models.team_assignment import TeamAssignment
from app.models.user import User
from app.repositories.users import UserRepository
from app.schemas.common import APIModel, CursorPage
from app.services.audit import audit_context_from_request, record_event
from app.utils.pagination import decode_cursor, encode_cursor

router = APIRouter()
Viewer = Annotated[User, Depends(require_permission(PermissionCode.TEAMS_VIEW))]
Manager = Annotated[User, Depends(require_permission(PermissionCode.TEAMS_MANAGE))]


class Person(APIModel):
    id: int
    employee_no: str
    full_name: str
    department: str | None
    position: str | None


class Membership(APIModel):
    id: int
    supervisor_id: int
    operator_id: int
    is_active: bool


def _page(rows, model, limit):
    more = len(rows) > limit
    items = [model.model_validate(row) for row in rows[:limit]]
    return CursorPage[model](
        items=items,
        limit=limit,
        has_more=more,
        next_cursor=encode_cursor(items[-1].id) if more else None,
    )


@router.get("/supervisors", response_model=CursorPage[Person])
def supervisors(
    actor: Manager,
    db: DBSession,
    limit: PageLimit,
    cursor: str | None = None,
    search: str | None = Query(None, max_length=100),
):
    rows = UserRepository(db).list_active_supervisors(
        actor=actor,
        limit=limit + 1,
        cursor_id=decode_cursor(cursor),
        search=search,
    )
    return _page(rows, Person, limit)


@router.get("/operators", response_model=CursorPage[Person])
def operators(
    actor: Viewer,
    db: DBSession,
    limit: PageLimit,
    cursor: str | None = None,
    search: str | None = Query(None, max_length=100),
):
    """All active operators for administrators, assigned operators for employees."""
    rows = UserRepository(db).list_active_operators(
        actor=actor,
        limit=limit + 1,
        cursor_id=decode_cursor(cursor),
        search=search,
    )
    return _page(rows, Person, limit)


@router.get("/memberships", response_model=CursorPage[Membership])
def memberships(
    actor: Viewer,
    db: DBSession,
    limit: PageLimit,
    supervisor_id: int | None = Query(None, ge=1),
    operator_id: int | None = Query(None, ge=1),
    cursor: str | None = None,
):
    stmt = select(TeamAssignment).where(TeamAssignment.is_active.is_(True))
    if actor.role != UserRole.ADMIN.value:
        stmt = stmt.where(
            TeamAssignment.supervisor_id == actor.id,
            TeamAssignment.operator_id.in_(UserRepository(db).active_operator_ids_query(actor=actor)),
        )
    if supervisor_id is not None:
        stmt = stmt.where(TeamAssignment.supervisor_id == supervisor_id)
    if operator_id is not None:
        stmt = stmt.where(TeamAssignment.operator_id == operator_id)
    cursor_id = decode_cursor(cursor)
    if cursor_id is not None:
        stmt = stmt.where(TeamAssignment.id < cursor_id)
    rows = list(db.scalars(stmt.order_by(TeamAssignment.id.desc()).limit(limit + 1)))
    return _page(rows, Membership, limit)


def _set_membership(db, request, actor, supervisor_id, operator_id, active):
    if supervisor_id == operator_id or min(supervisor_id, operator_id) < 1:
        raise AppError(422, "invalid_team", "Select different supervisor and operator accounts")
    try:
        # Use consistent account lock ordering, including on concurrent first inserts.
        users = {
            u.id: u
            for u in db.scalars(
                select(User)
                .where(User.id.in_([supervisor_id, operator_id]))
                .order_by(User.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        }
        if active and (
            len(users) != 2
            or not all(u.is_active for u in users.values())
            or users[supervisor_id].role != UserRole.EMPLOYEE.value
            or users[operator_id].role != UserRole.OPERATOR.value
        ):
            raise AppError(422, "invalid_team", "Select an active employee and active operator")
        link = db.scalar(
            select(TeamAssignment)
            .where(
                TeamAssignment.supervisor_id == supervisor_id,
                TeamAssignment.operator_id == operator_id,
            )
            .with_for_update()
        )
        if link is None and not active:
            return None
        if link is not None and link.is_active == active:
            return Membership.model_validate(link)
        if link is None:
            link = TeamAssignment(supervisor_id=supervisor_id, operator_id=operator_id, created_by_user_id=actor.id)
            db.add(link)
            event = AuditEventType.TEAM_OPERATOR_ASSIGNED
        else:
            event = AuditEventType.TEAM_OPERATOR_REASSIGNED if active else AuditEventType.TEAM_OPERATOR_REMOVED
        link.is_active = active
        link.updated_by_user_id = actor.id
        db.flush()
        result = Membership.model_validate(link)
        record_event(
            db,
            event_type=event.value,
            context=audit_context_from_request(request),
            actor_user_id=actor.id,
            actor_type="user",
            target_type="team_assignment",
            target_id=str(link.id),
            metadata=result.model_dump(),
        )
        db.commit()
        return result
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "team_conflict", "Team changed concurrently. Reload and retry.") from exc
    except Exception:
        db.rollback()
        raise


@router.put("/memberships/{supervisor_id}/{operator_id}", response_model=Membership)
def assign(supervisor_id: int, operator_id: int, request: Request, actor: Manager, db: DBSession):
    return _set_membership(db, request, actor, supervisor_id, operator_id, True)


@router.delete("/memberships/{supervisor_id}/{operator_id}", status_code=204)
def remove(supervisor_id: int, operator_id: int, request: Request, actor: Manager, db: DBSession):
    _set_membership(db, request, actor, supervisor_id, operator_id, False)
    return Response(status_code=204)
