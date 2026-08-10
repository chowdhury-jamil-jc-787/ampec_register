"""Cross-database SQLAlchemy column types.

Production is MySQL/MariaDB. SQLite variants keep local tests and developer
smoke environments useful without weakening the production schema.
"""

from sqlalchemy import BigInteger, DateTime, Integer
from sqlalchemy.dialects.mysql import DATETIME as MYSQL_DATETIME

BIGINT = BigInteger().with_variant(Integer, "sqlite")
DATETIME_UTC = DateTime().with_variant(MYSQL_DATETIME(fsp=6), "mysql")
