from app.utils.pagination import decode_cursor, encode_cursor


def test_cursor_round_trip() -> None:
    cursor = encode_cursor(987654321)
    assert cursor is not None
    assert decode_cursor(cursor) == 987654321
