"""Simplify Shift identity.

Revision ID: 0006_shift_time_name
Revises: 0005_shift_management
Create Date: 2026-09-07

Changes Shift Management so:

- Shift code is removed.
- Shift name remains stored.
- Shift name is generated from start_time and end_time.
- Existing Shift names are converted to the new generated format.

Examples:

    08:00 -> 21:00
        8am - 9pm

    09:30 -> 17:30
        9:30am - 5:30pm

    18:00 -> 02:00
        6pm - 2am

The downgrade cannot restore the original user-entered Shift codes
because they are intentionally removed by this migration.

If downgraded, replacement unique codes are generated as:

    SHIFT1
    SHIFT2
    SHIFT3
    ...
"""

from collections.abc import Sequence
from datetime import datetime, time

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = "0006_shift_time_name"
down_revision: str | None = "0005_shift_management"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# ============================================================
# Internal Helpers
# ============================================================


def _coerce_time(
    value: object,
) -> time:
    """Convert a database TIME result into datetime.time.

    MySQL normally returns datetime.time.

    SQLite or another driver may return a string instead, so the
    migration handles both forms.
    """

    if isinstance(
        value,
        time,
    ):
        return value

    if isinstance(
        value,
        datetime,
    ):
        return value.time()

    if isinstance(
        value,
        str,
    ):
        return time.fromisoformat(
            value
        )

    raise RuntimeError(
        "Unable to convert Shift time value: "
        f"{value!r}"
    )


def _format_shift_time(
    value: time,
) -> str:
    """Return the compact 12-hour Shift time label.

    Examples:

        08:00:00 -> 8am
        09:30:00 -> 9:30am
        12:00:00 -> 12pm
        18:00:00 -> 6pm
        21:00:00 -> 9pm
        02:00:00 -> 2am
    """

    hour_12 = (
        value.hour % 12
        or 12
    )

    suffix = (
        "am"
        if value.hour < 12
        else "pm"
    )

    if value.second:
        return (
            f"{hour_12}:"
            f"{value.minute:02d}:"
            f"{value.second:02d}"
            f"{suffix}"
        )

    if value.minute:
        return (
            f"{hour_12}:"
            f"{value.minute:02d}"
            f"{suffix}"
        )

    return (
        f"{hour_12}"
        f"{suffix}"
    )


def _generate_shift_name(
    *,
    start_time: time,
    end_time: time,
) -> str:
    """Generate the stored Shift name from Start Time and End Time."""

    return (
        f"{_format_shift_time(start_time)}"
        " - "
        f"{_format_shift_time(end_time)}"
    )


def _update_existing_shift_names() -> None:
    """Convert all existing Shift names to the generated format."""

    bind = op.get_bind()

    shifts_table = sa.table(
        "shifts",
        sa.column(
            "id",
            sa.BigInteger(),
        ),
        sa.column(
            "name",
            sa.String(length=100),
        ),
        sa.column(
            "start_time",
            sa.Time(),
        ),
        sa.column(
            "end_time",
            sa.Time(),
        ),
    )

    rows = (
        bind.execute(
            sa.select(
                shifts_table.c.id,
                shifts_table.c.start_time,
                shifts_table.c.end_time,
            )
        )
        .mappings()
        .all()
    )

    for row in rows:
        start_time_value = (
            _coerce_time(
                row["start_time"]
            )
        )

        end_time_value = (
            _coerce_time(
                row["end_time"]
            )
        )

        generated_name = (
            _generate_shift_name(
                start_time=(
                    start_time_value
                ),
                end_time=(
                    end_time_value
                ),
            )
        )

        bind.execute(
            shifts_table.update()
            .where(
                shifts_table.c.id
                == row["id"]
            )
            .values(
                name=generated_name
            )
        )


# ============================================================
# Upgrade
# ============================================================


def upgrade() -> None:
    # ========================================================
    # Step 1
    #
    # Convert existing manually-entered Shift names to the new
    # automatically generated time format.
    # ========================================================

    _update_existing_shift_names()

    # ========================================================
    # Step 2
    #
    # Remove the old Shift Code infrastructure.
    #
    # 0005 created:
    #
    #     code
    #     uq_shifts_code
    #     ix_shifts_code
    #
    # The application no longer uses any of them.
    #
    # batch_alter_table keeps this migration compatible with
    # SQLite integration tests as well as production MySQL.
    # ========================================================

    with op.batch_alter_table(
        "shifts"
    ) as batch_op:
        batch_op.drop_index(
            "ix_shifts_code"
        )

        batch_op.drop_constraint(
            "uq_shifts_code",
            type_="unique",
        )

        batch_op.drop_column(
            "code"
        )


# ============================================================
# Downgrade
# ============================================================


def downgrade() -> None:
    # ========================================================
    # Re-create the old code column temporarily as nullable.
    #
    # The original code values cannot be restored because they
    # were intentionally deleted during upgrade.
    # ========================================================

    with op.batch_alter_table(
        "shifts"
    ) as batch_op:
        batch_op.add_column(
            sa.Column(
                "code",
                sa.String(length=50),
                nullable=True,
            )
        )

    # ========================================================
    # Generate replacement unique codes.
    #
    # Example:
    #
    #     id = 1 -> SHIFT1
    #     id = 2 -> SHIFT2
    #
    # This allows the old schema to become valid again without
    # pretending the deleted original Shift codes can be recovered.
    # ========================================================

    bind = op.get_bind()

    shifts_table = sa.table(
        "shifts",
        sa.column(
            "id",
            sa.BigInteger(),
        ),
        sa.column(
            "code",
            sa.String(length=50),
        ),
    )

    rows = (
        bind.execute(
            sa.select(
                shifts_table.c.id
            )
        )
        .mappings()
        .all()
    )

    for row in rows:
        generated_code = (
            f"SHIFT{row['id']}"
        )

        bind.execute(
            shifts_table.update()
            .where(
                shifts_table.c.id
                == row["id"]
            )
            .values(
                code=generated_code
            )
        )

    # ========================================================
    # Restore the original 0005 constraints.
    # ========================================================

    with op.batch_alter_table(
        "shifts"
    ) as batch_op:
        batch_op.alter_column(
            "code",
            existing_type=(
                sa.String(length=50)
            ),
            nullable=False,
        )

        batch_op.create_unique_constraint(
            "uq_shifts_code",
            [
                "code",
            ],
        )

        batch_op.create_index(
            "ix_shifts_code",
            [
                "code",
            ],
            unique=False,
        )