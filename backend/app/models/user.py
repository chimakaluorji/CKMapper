from app.store import Doc, now


class User(Doc):
    __collection__ = "users"
    __fields__ = {"id": None, "email": None, "password_hash": None, "is_admin": True, "created_at": now}
