from app.auth.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)


def test_password_hash_roundtrip():
    h = hash_password("password")
    assert h != "password"
    assert verify_password("password", h)
    assert not verify_password("wrong", h)


def test_token_kinds_are_not_interchangeable():
    access = create_access_token("a@b.ca")
    refresh = create_refresh_token("a@b.ca")
    assert decode_token(access, "access") == "a@b.ca"
    assert decode_token(access, "refresh") is None
    assert decode_token(refresh, "access") is None
    assert decode_token("garbage", "access") is None
