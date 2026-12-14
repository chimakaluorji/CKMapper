"""CKMapper keeps everything in MongoDB:
  - its own records (users, projects, runs, steps, decisions, ...): app/store.py, app/models;
  - the schemas and data being mapped (global_schema.<table>, src_<name>.<table>) and the loads: app/schemas/catalog.py.
"""
from app.store import SessionLocal, get_db  # noqa: F401
