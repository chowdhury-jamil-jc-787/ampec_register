"""Guest registration and visit contracts."""

from datetime import datetime
from decimal import Decimal

from pydantic import Field, field_validator

from app.schemas.common import APIModel


class GuestRegisterRequest(APIModel):

    full_name: str = Field(
        min_length=2,
        max_length=200,
    )

    company_name: str = Field(
        min_length=2,
        max_length=200,
    )

    reason: str = Field(
        min_length=2,
        max_length=500,
    )

    host_name: str | None = Field(
        default=None,
        max_length=200,
    )


# ============================================================
# Administrator Guest Update
# ============================================================


class AdminGuestUpdateRequest(APIModel):
    """Partial update contract for Admin Guest Management.

    Only administrator-editable descriptive guest fields are exposed.

    System-controlled visit fields are intentionally NOT accepted here,
    including:

    - status
    - check_in_at
    - check_out_at
    - GPS coordinates
    - GPS accuracy
    - geofence distance
    - created_at

    All properties are optional because PATCH performs a partial update.

    Omitting a field preserves its current database value.

    For required guest text fields:

        full_name
        company_name
        reason

    explicitly sending null is not allowed.

    host_name may explicitly be set to null to clear it.
    """

    full_name: str | None = Field(
        default=None,
        min_length=2,
        max_length=200,
    )

    company_name: str | None = Field(
        default=None,
        min_length=2,
        max_length=200,
    )

    reason: str | None = Field(
        default=None,
        min_length=2,
        max_length=500,
    )

    host_name: str | None = Field(
        default=None,
        max_length=200,
    )

    @field_validator(
        "full_name",
        "company_name",
        "reason",
        mode="before",
    )
    @classmethod
    def validate_required_patch_text(
        cls,
        value: object,
    ) -> object:
        """Trim required text and reject explicit null values.

        The validator is only executed for fields supplied by the
        PATCH request.

        Therefore:

            field omitted
                -> existing database value is preserved

            field = null
                -> validation error

            field = "  Jamil  "
                -> "Jamil"
        """

        if value is None:
            raise ValueError(
                "Field cannot be null"
            )

        if isinstance(
            value,
            str,
        ):
            return value.strip()

        return value

    @field_validator(
        "host_name",
        mode="before",
    )
    @classmethod
    def normalize_optional_host_name(
        cls,
        value: object,
    ) -> object:
        """Trim host_name while allowing it to be cleared.

        Examples:

            "  Fayezur Rahman  "
                -> "Fayezur Rahman"

            ""
                -> None

            "   "
                -> None

            null
                -> None
        """

        if value is None:
            return None

        if isinstance(
            value,
            str,
        ):
            value = value.strip()

            if not value:
                return None

        return value


class GuestPublic(APIModel):

    id: int

    full_name: str

    company_name: str

    reason: str

    host_name: str | None

    status: str

    check_in_at: datetime | None

    check_out_at: datetime | None

    check_in_latitude: Decimal | None

    check_in_longitude: Decimal | None

    check_in_accuracy: Decimal | None

    check_in_distance: Decimal | None

    check_out_latitude: Decimal | None

    check_out_longitude: Decimal | None

    check_out_accuracy: Decimal | None

    check_out_distance: Decimal | None

    created_at: datetime


class GuestRegisterResponse(APIModel):

    success: bool = True

    message: str

    guest_token: str

    token_type: str = "bearer"

    expires_in_seconds: int

    guest: GuestPublic


class GuestActionResponse(APIModel):

    success: bool = True

    message: str

    distance_from_site_meters: float

    guest: GuestPublic