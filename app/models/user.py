"""Employee/operator/admin account model."""

from datetime import datetime

from sqlalchemy import Boolean, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.model_mixins import BigIntPrimaryKeyMixin, TimestampMixin
from app.db.types import DATETIME_UTC
from app.domain.enums import UserRole


class User(BigIntPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        Index("ix_users_role_active_id", "role", "is_active", "id"),
        Index("ix_users_department_active_id", "department", "is_active", "id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    # ============================================================
    # Employee Identity
    # ============================================================

    employee_no: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
    )

    username: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
    )

    email: Mapped[str | None] = mapped_column(
        String(254),
        unique=True,
        nullable=True,
    )

    full_name: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
    )

    # ============================================================
    # Employee Information
    # ============================================================

    department: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    position: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True,
    )

    access_page: Mapped[str] = mapped_column(
        String(20),
        default="employee",
        nullable=False,
    )

    # ============================================================
    # Authentication / Authorization
    # ============================================================

    password_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    role: Mapped[str] = mapped_column(
        String(20),
        default=UserRole.EMPLOYEE.value,
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    last_login_at: Mapped[datetime | None] = mapped_column(
        DATETIME_UTC,
        nullable=True,
    )