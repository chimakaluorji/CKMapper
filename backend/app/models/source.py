from app.store import Doc, now


class Source(Doc):
    __collection__ = "sources"
    __fields__ = {"id": None, "name": None, "schema_name": None, "description": None, "created_at": now}


class Profile(Doc):
    """Statistics of one source column (the data itself stays in PostgreSQL)."""
    __collection__ = "profiles"
    __fields__ = {"id": None, "source_id": None, "table_name": None, "column_name": None, "profile": dict,
                  "profiled_at": now}
