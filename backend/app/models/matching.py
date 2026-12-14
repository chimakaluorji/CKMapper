from app.store import Doc, now


class SettingRow(Doc):
    __collection__ = "settings"
    __key__ = "key"
    __auto_id__ = False
    __fields__ = {"key": None, "value": None}


class Project(Doc):
    __collection__ = "projects"
    __fields__ = {"id": None, "name": None, "description": None, "global_tables": list, "source_ids": list,
                  "params": dict, "created_at": now}


class MatchResult(Doc):
    """Outcome for one global column against one source: the deferral action and why."""
    __collection__ = "match_results"
    __fields__ = {"id": None, "project_id": None, "source_id": None, "global_table": None, "global_column": None,
                  "is_key": False, "action": None,  # accept | ask | reject | auto_accept | auto_reject
                  "reason": None, "disagreement": False, "priority": 0.0, "llm_used": False, "created_at": now}


class Candidate(Doc):
    __collection__ = "candidates"
    __fields__ = {"id": None, "result_id": None, "source_table": None, "source_column": None, "scores": dict,
                  "combined": 0.0, "rank": None, "llm_rank": None, "rationale": None, "is_top": False}


class LlmCache(Doc):
    """Stored model replies keyed by the exact request, so an identical request is never paid for twice."""
    __collection__ = "llm_cache"
    __key__ = "key"
    __auto_id__ = False
    __fields__ = {"key": None, "provider": None, "model": None, "response": None, "tokens_in": 0, "tokens_out": 0,
                  "hits": 0, "created_at": now}


class LlmCall(Doc):
    __collection__ = "llm_calls"
    __fields__ = {"id": None, "project_id": None, "provider": None, "model": None, "purpose": None, "tokens_in": 0,
                  "tokens_out": 0, "cost_usd": 0.0, "ok": True, "error": None, "created_at": now}


def candidate_order(c: "Candidate") -> tuple:
    """LLM order first (candidates without an LLM rank last), then score rank."""
    return (c.llm_rank is None, c.llm_rank or 0, c.rank or 0)
