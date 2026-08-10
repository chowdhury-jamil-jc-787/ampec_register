"""Delete old refresh-token records in bounded batches.

Run from cron during low-traffic periods. The script intentionally deletes only
records that are expired or were revoked long ago, keeping the table compact.
"""

import argparse
from datetime import timedelta

from sqlalchemy import delete, or_, select

from app.core.time import utc_now
from app.db.session import SessionLocal
from app.models.refresh_token import RefreshToken


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch-size", type=int, default=5000)
    parser.add_argument("--revoked-retention-days", type=int, default=30)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    cutoff = utc_now() - timedelta(days=args.revoked_retention_days)
    total = 0

    while True:
        with SessionLocal() as db:
            ids = list(
                db.scalars(
                    select(RefreshToken.id)
                    .where(
                        or_(
                            RefreshToken.expires_at < utc_now(),
                            RefreshToken.revoked_at < cutoff,
                        )
                    )
                    .order_by(RefreshToken.id)
                    .limit(args.batch_size)
                )
            )
            if not ids:
                break
            db.execute(delete(RefreshToken).where(RefreshToken.id.in_(ids)))
            db.commit()
            total += len(ids)
            print(f"Deleted {len(ids)} token rows (total {total})")

    print(f"Cleanup complete. Deleted {total} rows.")


if __name__ == "__main__":
    main()
