from app.web import password


def test_hash_and_verify_roundtrip():
    stored = password.hash_password("secret-123")
    assert stored != "secret-123" and password.verify("secret-123", stored)
    assert not password.verify("wrong", stored)


def test_hash_is_salted_per_call():
    assert password.hash_password("x") != password.hash_password("x")
