from app.store import Doc, now


class Run(Doc):
    __collection__ = "runs"
    __fields__ = {"id": None, "project_id": None, "status": None, "use_llm": True, "error": None, "created_at": now,
                  "finished_at": None}


class Step(Doc):
    __collection__ = "steps"
    __fields__ = {"id": None, "project_id": None, "run_id": None, "step_no": None, "type": None, "status": None,
                  "message": None, "payload": dict, "depends_on": list, "created_at": now, "reverted_at": None}


class Question(Doc):
    __collection__ = "questions"
    __fields__ = {"id": None, "project_id": None, "run_id": None, "step_id": None, "result_id": None, "source_id": None,
                  "status": "open", "priority": 0.0, "created_at": now, "answered_at": None}


class Decision(Doc):
    __collection__ = "decisions"
    __fields__ = {"id": None, "project_id": None, "step_id": None, "outcome": None, "actor": None, "global_table": None,
                  "global_column": None, "source_id": None, "source_table": None, "source_column": None, "reason": None,
                  "evidence": dict, "created_at": now}


class Event(Doc):
    __collection__ = "events"
    __fields__ = {"id": None, "project_id": None, "run_id": None, "kind": None, "step_no": None, "status": None,
                  "message": None, "payload": dict, "created_at": now}
