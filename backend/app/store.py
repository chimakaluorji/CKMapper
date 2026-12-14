"""MongoDB storage for CKMapper's own records (users, projects, runs, steps, decisions, ...).

The schemas and rows being mapped live in the same database; see schemas/catalog.py.

`Session` is a small unit of work with the same habits the code had with SQLAlchemy:
  - `add()` new documents; they get integer ids (from a `counters` collection) when the session is flushed;
  - change attributes of loaded documents; `commit()` writes only the changed fields ($set);
  - `rollback()` drops pending inserts and deletes and restores changed attributes;
  - an identity map returns the same Python object for the same document within one session.
Changes are tracked per attribute assignment (not in-place mutation of a dict or list), exactly as SQLAlchemy did for
the JSON columns, so the code keeps reassigning e.g. `step.payload = {**step.payload, ...}`.
"""
import copy
import threading
from datetime import datetime, timezone

from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument

from app.config import settings

_client: MongoClient | None = None
_lock = threading.Lock()


def mongo_db():
    """The CKMapper database (one client per process; pymongo pools connections and is thread-safe)."""
    global _client
    with _lock:
        if _client is None:
            _client = MongoClient(settings.mongodb_url, tz_aware=True, serverSelectionTimeoutMS=20000,
                                  appname="ckmapper")
        return _client[settings.mongodb_db]


def now() -> datetime:
    return datetime.now(timezone.utc)


_MISSING = object()


class Doc:
    """Base class of a stored document. Subclasses set the collection, the key field and the fields with defaults
    (a callable default is called, a dict/list default is copied)."""

    __collection__ = ""
    __key__ = "id"          # stored as _id
    __auto_id__ = True      # integer ids from the counters collection
    __fields__: dict = {}

    def __init__(self, **kw):
        object.__setattr__(self, "_tracked", False)
        object.__setattr__(self, "_orig", {})
        for name, default in self.__fields__.items():
            v = kw.pop(name, _MISSING)
            if v is _MISSING:
                v = default() if callable(default) else copy.deepcopy(default)
            object.__setattr__(self, name, v)
        if kw:
            raise TypeError(f"{type(self).__name__} has no field(s) {', '.join(kw)}")

    def __setattr__(self, name, value):
        if self._tracked and name in self.__fields__ and name not in self._orig:
            self._orig[name] = getattr(self, name)
        object.__setattr__(self, name, value)

    def __repr__(self):
        return f"<{type(self).__name__} {getattr(self, self.__key__)}>"

    def to_doc(self) -> dict:
        d = {n: getattr(self, n) for n in self.__fields__ if n != self.__key__}
        d["_id"] = getattr(self, self.__key__)
        return d

    @classmethod
    def from_doc(cls, d: dict) -> "Doc":
        obj = cls.__new__(cls)
        object.__setattr__(obj, "_tracked", False)
        object.__setattr__(obj, "_orig", {})
        for name, default in cls.__fields__.items():
            v = d.get("_id") if name == cls.__key__ else d.get(name, _MISSING)
            if v is _MISSING:
                v = default() if callable(default) else copy.deepcopy(default)
            object.__setattr__(obj, name, v)
        return obj

    def _changes(self) -> dict:
        return {n: getattr(self, n) for n in self._orig}


def _id_filter(model, filt):
    """Allow filters on the key field by its Python name ('id' -> '_id')."""
    if not filt:
        return {}
    out = {}
    for k, v in filt.items():
        if k == model.__key__:
            k = "_id"
        elif k in ("$or", "$and", "$nor"):
            v = [_id_filter(model, x) for x in v]
        out[k] = v
    return out


def _sort(model, sort):
    if not sort:
        return None
    spec = [sort] if isinstance(sort, tuple) else sort
    return [("_id" if f == model.__key__ else f, DESCENDING if d in (-1, "desc") else ASCENDING) for f, d in spec]


class Session:
    def __init__(self, db=None):
        self.db = db if db is not None else mongo_db()
        self._map: dict[tuple[str, object], Doc] = {}
        self._new: list[Doc] = []
        self._deleted: list[Doc] = []

    # ---- context manager, so `with SessionLocal() as db:` keeps working
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self) -> None:
        self._map.clear()
        self._new.clear()
        self._deleted.clear()

    def coll(self, model):
        return self.db[model.__collection__]

    # ---- reading
    def _adopt(self, model, d: dict) -> Doc:
        ident = (model.__collection__, d["_id"])
        obj = self._map.get(ident)
        if obj is None:
            obj = model.from_doc(d)
            object.__setattr__(obj, "_tracked", True)
            self._map[ident] = obj
        return obj

    def get(self, model, key):
        if key is None:
            return None
        obj = self._map.get((model.__collection__, key))
        if obj is not None:
            return None if obj in self._deleted else obj
        d = self.coll(model).find_one({"_id": key})
        return self._adopt(model, d) if d else None

    def find(self, model, filt: dict | None = None, sort=None, limit: int = 0, skip: int = 0) -> list:
        cur = self.coll(model).find(_id_filter(model, filt))
        s = _sort(model, sort)
        if s:
            cur = cur.sort(s)
        if skip:
            cur = cur.skip(skip)
        if limit:
            cur = cur.limit(limit)
        return [o for o in (self._adopt(model, d) for d in cur) if o not in self._deleted]

    def first(self, model, filt: dict | None = None, sort=None):
        found = self.find(model, filt, sort, limit=1)
        return found[0] if found else None

    def count(self, model, filt: dict | None = None) -> int:
        return self.coll(model).count_documents(_id_filter(model, filt))

    def max(self, model, field: str, filt: dict | None = None):
        d = self.coll(model).find_one(_id_filter(model, filt), sort=_sort(model, [(field, -1)]), projection={field: 1})
        return None if d is None else d.get("_id" if field == model.__key__ else field)

    def aggregate(self, model, pipeline: list) -> list[dict]:
        return list(self.coll(model).aggregate(pipeline))

    # ---- writing
    def add(self, obj: Doc) -> None:
        if obj._tracked or obj in self._new:
            return
        self._new.append(obj)

    def add_all(self, objs) -> None:
        for o in objs:
            self.add(o)

    def delete(self, obj: Doc) -> None:
        if obj in self._new:
            self._new.remove(obj)
        elif obj not in self._deleted:
            self._deleted.append(obj)

    def delete_many(self, model, filt: dict) -> int:
        """Delete matching documents now (not deferred to commit)."""
        ids = [d["_id"] for d in self.coll(model).find(_id_filter(model, filt), {"_id": 1})]
        if not ids:
            return 0
        n = self.coll(model).delete_many({"_id": {"$in": ids}}).deleted_count
        for i in ids:
            self._map.pop((model.__collection__, i), None)
        return n

    def update_many(self, model, filt: dict, update: dict) -> int:
        """Apply a MongoDB update now (for counters such as cache hits). Loaded objects are not refreshed."""
        return self.coll(model).update_many(_id_filter(model, filt), update).modified_count

    def _reserve_ids(self, collection: str, n: int) -> int:
        """Reserve n consecutive ids; returns the first."""
        doc = self.db["counters"].find_one_and_update({"_id": collection}, {"$inc": {"seq": n}}, upsert=True,
                                                     return_document=ReturnDocument.AFTER)
        return doc["seq"] - n + 1

    def flush(self) -> None:
        if self._new:
            by_coll: dict[str, list[Doc]] = {}
            for o in self._new:
                by_coll.setdefault(o.__collection__, []).append(o)
            for name, objs in by_coll.items():
                need = [o for o in objs if o.__auto_id__ and getattr(o, o.__key__) is None]
                if need:
                    first = self._reserve_ids(name, len(need))
                    for i, o in enumerate(need):
                        object.__setattr__(o, o.__key__, first + i)
                self.db[name].insert_many([o.to_doc() for o in objs], ordered=True)
                for o in objs:
                    object.__setattr__(o, "_tracked", True)
                    o._orig.clear()
                    self._map[(name, getattr(o, o.__key__))] = o
            self._new.clear()
        for o in self._deleted:
            self.coll(type(o)).delete_one({"_id": getattr(o, o.__key__)})
            self._map.pop((o.__collection__, getattr(o, o.__key__)), None)
        self._deleted.clear()
        for o in list(self._map.values()):
            if o._orig:
                changes = o._changes()
                changes.pop(o.__key__, None)
                if changes:
                    self.coll(type(o)).update_one({"_id": getattr(o, o.__key__)}, {"$set": changes})
                o._orig.clear()

    def commit(self) -> None:
        self.flush()

    def rollback(self) -> None:
        """Forget pending inserts and deletes, and undo attribute changes not yet written."""
        self._new.clear()
        self._deleted.clear()
        for o in self._map.values():
            for k, v in o._orig.items():
                object.__setattr__(o, k, v)
            o._orig.clear()


SessionLocal = Session


def get_db():
    db = Session()
    try:
        yield db
    finally:
        db.close()


# --------------------------------------------------------------------------------------------- indexes

INDEXES = {
    "users": [([("email", 1)], {"unique": True})],
    "sources": [([("name", 1)], {"unique": True})],
    "profiles": [([("source_id", 1), ("table_name", 1), ("column_name", 1)], {})],
    "projects": [([("name", 1)], {"unique": True})],
    "match_results": [([("project_id", 1), ("global_table", 1), ("global_column", 1)], {})],
    "candidates": [([("result_id", 1)], {})],
    "llm_calls": [([("project_id", 1)], {})],
    "runs": [([("project_id", 1), ("_id", -1)], {})],
    "steps": [([("project_id", 1), ("step_no", 1)], {"unique": True})],
    "questions": [([("project_id", 1), ("status", 1)], {}), ([("step_id", 1)], {})],
    "decisions": [([("project_id", 1), ("_id", -1)], {}), ([("step_id", 1)], {})],
    "events": [([("run_id", 1), ("_id", 1)], {}), ([("project_id", 1), ("_id", -1)], {})],
    "revert_events": [([("project_id", 1)], {})],
    "rules": [([("project_id", 1)], {})],
    "mapping_rules": [([("project_id", 1)], {})],
    "loads": [([("project_id", 1)], {}), ([("step_id", 1)], {})],
    "catalog_tables": [([("namespace", 1), ("table", 1)], {})],
}


def ensure_indexes(db=None) -> None:
    db = db if db is not None else mongo_db()
    for coll, specs in INDEXES.items():
        for keys, opts in specs:
            db[coll].create_index(keys, **opts)
