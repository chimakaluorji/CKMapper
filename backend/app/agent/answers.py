"""Turning a user's answer to a question into a decision, and parsing free-text commands."""
import re
from datetime import datetime, timezone

from app.agent.events import emit
from app.models import Candidate, Decision, MatchResult, Question, Run, Step, candidate_order
from app.store import Session


class CommandError(ValueError):
    pass


def parse_command(text: str, source_columns: list[tuple[str, str]]) -> tuple[str, tuple[str, str] | None, str | None]:
    """'use bd; it means birth date' -> ('accept', ('patients','bd'), 'it means birth date').

    Returns (action, (table, column) or None for the top candidate, note). Raises CommandError if not understood.
    """
    raw = (text or "").strip()
    if not raw:
        raise CommandError("Type a command such as 'use bd; it means birth date' or 'reject'.")
    head, _, tail = raw.partition(";")
    note = tail.strip() or None
    low = head.strip().lower()

    if re.match(r"^(reject|no|none|skip|no match)\b", low):
        return "reject", None, note
    m = re.match(r"^(?:use|map(?:\s+to)?|choose|pick|select)\s+([\w.]+)", low)
    if m:
        ref = m.group(1)
        matches = [(t, c) for t, c in source_columns if ref in (c.lower(), f"{t}.{c}".lower())]
        if not matches:
            raise CommandError(f"There is no source column '{ref}'.")
        if len(matches) > 1:
            raise CommandError(f"'{ref}' matches several columns ({', '.join(f'{t}.{c}' for t, c in matches)}); write table.column.")
        rest = head.strip()[m.end():].strip()
        return "accept", matches[0], note or rest or None
    if re.match(r"^(accept|yes|ok|confirm)\b", low):
        return "accept", None, note
    raise CommandError("I did not understand that. Try 'use <column>', 'use <table.column>; <why>', 'accept' or 'reject'.")


def answer_question(db: Session, q: Question, action: str, source: tuple[str, str] | None = None,
                    note: str | None = None, command: str | None = None, clicks: int | None = None) -> Step:
    """Resolve an open question. action: accept (top candidate or `source`) | reject."""
    if q.status != "open":
        raise ValueError("This question has already been answered.")
    res = db.get(MatchResult, q.result_id)
    step = db.get(Step, q.step_id)
    cands = sorted(db.find(Candidate, {"result_id": res.id}), key=candidate_order)
    chosen = None
    if action == "accept":
        if source is None:
            chosen = next((c for c in cands if c.is_top), None)
            if chosen is None:
                raise ValueError("There is no candidate to accept. Use Edit to pick a source column.")
            source = (chosen.source_table, chosen.source_column)
        else:
            chosen = next((c for c in cands if (c.source_table, c.source_column) == source), None)
    elif action != "reject":
        raise ValueError("Unknown action.")

    outcome = "accept" if action == "accept" else "reject"
    ref = f"{res.global_table}.{res.global_column}"
    how = "command" if command else ("chose another column" if (chosen is None or not chosen.is_top) and action == "accept" else "accepted suggestion")
    reason = f"User {how}" + (f': "{command}"' if command else "") + (f". Note: {note}" if note and not command else "")
    if command and note:
        reason += f" (note: {note})"
    evidence = {
        "question_id": q.id, "agent_reason": res.reason,
        "chosen_scores": chosen.scores if chosen else None, "chosen_combined": chosen.combined if chosen else None,
        "suggested": next(({"column": f"{c.source_table}.{c.source_column}", "combined": c.combined} for c in cands if c.is_top), None),
        "command": command, "note": note,
        # UI interactions spent on this answer (sent by the dialog); estimated when an API client does not say
        "clicks": clicks if clicks is not None else (2 if command else 1 if (chosen is not None and chosen.is_top) or action == "reject" else 3),
    }
    db.add(Decision(
        project_id=q.project_id, step_id=step.id, outcome=outcome, actor="user", global_table=res.global_table,
        global_column=res.global_column, source_id=q.source_id,
        source_table=source[0] if source else None, source_column=source[1] if source else None,
        reason=reason, evidence=evidence,
    ))
    step.status = "accepted" if action == "accept" else "rejected"
    step.payload = {**step.payload, "actor": "user", "source_table": source[0] if source else None,
                    "source_column": source[1] if source else None, "action": outcome}
    step.message = (f"You accepted {ref} ← {source[0]}.{source[1]}" if action == "accept" else f"You rejected {ref}: no source column")
    q.status = "answered"
    q.answered_at = datetime.now(timezone.utc)
    db.commit()

    emit(db, q.project_id, q.run_id, "step", step.message, status=step.status, step_no=step.step_no,
         payload={"question_id": q.id, "answered": True})
    _maybe_finish_run(db, q)
    return step


def _maybe_finish_run(db: Session, q: Question) -> None:
    if q.run_id is None:
        return
    run = db.get(Run, q.run_id)
    if run is None or run.status != "waiting":
        return
    open_count = db.count(Question, {"run_id": run.id, "status": "open"})
    if open_count == 0:
        run.status, run.finished_at = "completed", datetime.now(timezone.utc)
        db.commit()
        emit(db, run.project_id, run.id, "run_status", "All questions answered. Run completed.", status="completed")
