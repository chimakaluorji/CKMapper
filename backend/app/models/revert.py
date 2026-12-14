from app.store import Doc, now


class RevertEvent(Doc):
    __collection__ = "revert_events"
    __fields__ = {"id": None, "project_id": None, "root_step_no": None, "mode": None, "reverted_steps": list,
                  "kept_steps": list, "actor": "user", "reason_type": None, "reason_text": None, "instruction": None,
                  "rule_ids": list, "rerun_run_id": None, "created_at": now, "answered_at": None}


class Rule(Doc):
    """A learned rule: what the user told the agent after a revert. Applied to future matching in the project."""
    __collection__ = "rules"
    __fields__ = {"id": None, "project_id": None, "kind": None,  # avoid | prefer | forbid | note
                  "source_id": None, "global_table": None, "global_column": None, "source_table": None,
                  "source_column": None, "text": None, "active": True, "revert_id": None, "created_at": now}
