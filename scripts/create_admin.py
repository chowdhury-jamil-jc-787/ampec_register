"""Create the first Ampec Register administrator.

Usage:
    python scripts/create_admin.py --employee-no ADMIN001 --username admin \
        --full-name "Ampec Administrator" --email admin@example.com

The password is requested securely and is never echoed to the terminal.
"""

import argparse
import getpass

from sqlalchemy.exc import IntegrityError

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.domain.enums import UserRole
from app.models.user import User
from app.repositories.users import UserRepository


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create the first Ampec Register admin user")
    parser.add_argument("--employee-no", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--full-name", required=True)
    parser.add_argument("--email")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    password = getpass.getpass("Admin password (minimum 12 characters): ")
    if len(password) < 12:
        raise SystemExit("Password must be at least 12 characters")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        raise SystemExit("Passwords do not match")

    with SessionLocal() as db:
        repository = UserRepository(db)
        if repository.find_conflict(username=args.username, employee_no=args.employee_no, email=args.email):
            raise SystemExit("A user with that username, employee number, or email already exists")
        user = User(
            employee_no=args.employee_no,
            username=args.username,
            email=args.email,
            full_name=args.full_name,
            password_hash=hash_password(password),
            role=UserRole.ADMIN.value,
            is_active=True,
        )
        try:
            repository.add(user)
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise SystemExit("Could not create admin because the account conflicts with existing data") from exc
        print(f"Created admin user '{user.username}' with id={user.id}")


if __name__ == "__main__":
    main()
