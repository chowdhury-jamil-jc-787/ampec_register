from app.core.security import create_access_token, decode_token, hash_password, verify_password
from app.domain.enums import TokenType


def test_password_hash_round_trip() -> None:
    hashed = hash_password("A-secure-test-password-123")
    assert hashed != "A-secure-test-password-123"
    assert verify_password("A-secure-test-password-123", hashed) is True
    assert verify_password("wrong", hashed) is False


def test_access_token_round_trip() -> None:
    token, jti = create_access_token(123, "employee")
    payload = decode_token(token, TokenType.ACCESS)
    assert payload["sub"] == "123"
    assert payload["role"] == "employee"
    assert payload["jti"] == jti
