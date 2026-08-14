"""Cross-database SQLAlchemy column types.

Production is MySQL/MariaDB. SQLite variants keep local tests and developer
smoke environments useful without weakening the production schema.

Attendance timestamps are stored in UTC. The application/service layer is
responsible for converting them to BUSINESS_TIMEZONE when calculating
attendance business dates and displaying attendance history.
"""

from sqlalchemy import BigInteger, DateTime, Integer
from sqlalchemy.dialects.mysql import DATETIME as MYSQL_DATETIME


# MySQL production uses BIGINT.
# SQLite uses INTEGER so autoincrement/test behaviour remains compatible.
BIGINT = BigInteger().with_variant(
    Integer,
    "sqlite",
)


# MySQL stores microsecond-precision DATETIME values.
#
# Ampec Register treats these values as UTC throughout the persistence
# layer. MySQL DATETIME itself does not retain timezone information, so
# timezone conversion is handled by the application layer.
DATETIME_UTC = DateTime().with_variant(
    MYSQL_DATETIME(fsp=6),
    "mysql",
)