"""Learned rules: built from the user's feedback after a revert, applied to future matching.

Kinds:
  avoid   never map <global column> from <source table.column> (the match the user said was wrong)
  prefer  map <global column> from <source table.column> (what the user said to do instead) without asking
  forbid  <global column> has no source column: reject without asking
  note    free-text guidance, passed to the LLM as context
"""
from dataclasses import dataclass, field

from app.agent.answers import CommandError, parse_command
from app.models import Rule
from app.store import Session


@dataclass
class RuleSet:
    """The rules that apply to one (source, global column)."""

    avoid: set[tuple[str, str]] = field(default_factory=set)
    prefer: tuple[str, str] | None = None
    forbid: bool = False
    notes: list[str] = field(default_factory=list)
    ids: list[int] = field(default_factory=list)
    prefer_id: int | None = None
    forbid_id: int | None = None

    @property
    def empty(self) -> bool:
        return not self.ids


def load_rules(db: Session, project_id: int) -> list[Rule]:
    return db.find(Rule, {"project_id": project_id, "active": True}, sort=[("id", 1)])


def rules_for(rules: list[Rule], source_id: int, table: str, column: str) -> RuleSet:
    rs = RuleSet()
    for r in rules:
        if r.source_id not in (None, source_id):
            continue
        if r.global_table not in (None, table) or r.global_column not in (None, column):
            continue
        rs.ids.append(r.id)
        if r.kind == "avoid":
            rs.avoid.add((r.source_table, r.source_column))
        elif r.kind == "prefer":
            rs.prefer, rs.prefer_id = (r.source_table, r.source_column), r.id  # the newest wins
        elif r.kind == "forbid":
            rs.forbid, rs.forbid_id = True, r.id
        elif r.kind == "note":
            rs.notes.append(r.text)
    return rs


def rule_specs_from_feedback(step_payload: dict, reason_type: str, reason_text: str | None,
                             instruction: str | None, source_columns: list[tuple[str, str]]) -> tuple[list[dict], list[int]]:
    """Turn the user's 'why' and 'what to do instead' into rule specs (dicts for Rule) plus rule ids to deactivate.

    The 'what instead' text is read like a command ('use adm_dt', 'reject'); anything else is kept as a note.
    """
    scope = {"source_id": step_payload.get("source_id"), "global_table": step_payload.get("global_table"),
             "global_column": step_payload.get("global_column")}
    ref = f"{scope['global_table']}.{scope['global_column']}"
    wrong = (step_payload.get("source_table"), step_payload.get("source_column"))
    specs: list[dict] = []
    deactivate: list[int] = []
    why = (reason_text or "").strip()
    todo = (instruction or "").strip()

    if reason_type == "wrong_match" and all(wrong):
        specs.append({**scope, "kind": "avoid", "source_table": wrong[0], "source_column": wrong[1],
                      "text": f"{ref} must not come from {wrong[0]}.{wrong[1]}" + (f" ({why})" if why else "")})
    if reason_type == "wrong_rule":
        deactivate = list(step_payload.get("rule_ids") or [])

    parsed = None
    if todo:
        try:
            parsed = parse_command(todo, source_columns)
        except CommandError:
            parsed = None
    if parsed and parsed[0] == "reject":
        specs.append({**scope, "kind": "forbid", "text": f"{ref} has no source column" + (f" ({why or todo})")})
    elif parsed and parsed[0] == "accept" and parsed[1] is not None:
        t, c = parsed[1]
        specs.append({**scope, "kind": "prefer", "source_table": t, "source_column": c,
                      "text": f"{ref} comes from {t}.{c}" + (f" ({why or parsed[2] or todo})")})
    is_command = parsed is not None and (parsed[0] == "reject" or parsed[1] is not None)
    # a command's own explanation ("use bd; it means birth date") is kept as guidance; free text is kept whole
    note_parts = [p for p in (why, (parsed[2] if is_command else todo)) if p]
    if note_parts:
        specs.append({**scope, "kind": "note", "text": f"{ref}: " + " — ".join(note_parts)})
    return specs, deactivate
