"""Role-based permission models."""

from sqlalchemy import (
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.model_mixins import (
    BigIntPrimaryKeyMixin,
    TimestampMixin,
)


class Permission(
    BigIntPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    """
    Master permission definition.

    Examples:

        dashboard.view
        users.view
        guests.edit
        shifts.manage

    Permission codes are stable backend identifiers and should not
    be changed casually after they are used by role assignments.
    """

    __tablename__ = "permissions"

    __table_args__ = (
        Index(
            "ix_permissions_code",
            "code",
        ),
        {
            "mysql_engine": "InnoDB",
            "mysql_charset": "utf8mb4",
        },
    )

    # ============================================================
    # Permission Identity
    # ============================================================

    code: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
    )

    name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )


class RolePermission(
    BigIntPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    """
    Map a backend role to a permission.

    Example:

        role = "operator"
        permission_id = 5

    This means every user whose backend role is "operator" receives
    the linked permission.

    access_page is intentionally NOT involved in this model.
    """

    __tablename__ = "role_permissions"

    __table_args__ = (
        UniqueConstraint(
            "role",
            "permission_id",
            name="uq_role_permissions_role_permission",
        ),
        Index(
            "ix_role_permissions_role_id",
            "role",
            "id",
        ),
        Index(
            "ix_role_permissions_permission_id",
            "permission_id",
            "id",
        ),
        {
            "mysql_engine": "InnoDB",
            "mysql_charset": "utf8mb4",
        },
    )

    # ============================================================
    # Role
    # ============================================================

    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    # ============================================================
    # Permission
    # ============================================================

    permission_id: Mapped[int] = mapped_column(
        ForeignKey(
            "permissions.id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )