from app.store import Doc, now


class MappingRule(Doc):
    """One generated load: all accepted columns of one global table coming from one source table. `pipeline` is the
    load written as a MongoDB aggregation pipeline (see app/loadgen.py)."""
    __collection__ = "mapping_rules"
    __fields__ = {"id": None, "project_id": None, "source_id": None, "global_table": None, "source_table": None,
                  "columns": list, "pipeline": None, "created_at": now, "updated_at": now}


class Load(Doc):
    __collection__ = "loads"
    __fields__ = {"id": None, "project_id": None, "rule_id": None, "step_id": None, "load_step_id": None,
                  "global_table": None, "source_table": None, "rows": 0, "status": None, "error": None,
                  "violations": list, "rows_deleted": None, "created_at": now, "reverted_at": None}
