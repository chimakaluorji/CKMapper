"""The agent: matches each global column, accepts / rejects / asks per the deferral policy, and logs every step.

One worker thread per run. Asked columns do not block the run: they become open questions (the step stays
'asked') while the agent carries on, and the run ends 'waiting' until they are answered.
Steps form a dependency graph: a column step depends on the key step of its global table, so reverting a key
later rolls back its dependants (Phase 5).
"""
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from app.agent.events import emit
from app.combiner import active_matchers
from app.config import settings as env
from app.db import SessionLocal
from app.deferral import ACCEPT, ASK, AUTO_ACCEPT, AUTO_REJECT, REJECT, apply_budget, question_priority
from app.matching import (MATCHER_CLASSES, delete_results, load_global_columns, load_source_columns, make_reranker,
                          match_one, persist_item)
from app.models import Candidate, Decision, LlmCall, Profile, Project, Question, Run, Source, Step, candidate_order
from app.profiler import profile_source
from app.rules.engine import load_rules, rules_for
from app.settings_store import effective_settings

ACTIVE = ("running", "paused")


class Stopped(Exception):
    pass


class RunController:
    def __init__(self) -> None:
        self.paused = threading.Event()
        self.stopped = threading.Event()
        self.thread: threading.Thread | None = None

    def checkpoint(self) -> None:
        while self.paused.is_set() and not self.stopped.is_set():
            time.sleep(0.2)
        if self.stopped.is_set():
            raise Stopped()


class RunManager:
    def __init__(self) -> None:
        self._ctl: dict[int, RunController] = {}
        self._lock = threading.Lock()

    def get(self, run_id: int) -> RunController | None:
        return self._ctl.get(run_id)

    def start(self, db, project_id: int, use_llm: bool) -> Run:
        with self._lock:
            busy = db.first(Run, {"project_id": project_id, "status": {"$in": list(ACTIVE)}})
            if busy is not None:
                raise ValueError(f"Run {busy.id} is already {busy.status} for this project.")
            run = Run(project_id=project_id, status="running", use_llm=use_llm)
            db.add(run)
            db.commit()
            ctl = RunController()
            self._ctl[run.id] = ctl
            ctl.thread = threading.Thread(target=execute_run, args=(run.id, ctl), name=f"run-{run.id}", daemon=True)
            ctl.thread.start()
            return run

    def pause(self, db, run: Run) -> None:
        ctl = self._ctl.get(run.id)
        if run.status != "running" or ctl is None:
            raise ValueError("Only a running run can be paused.")
        ctl.paused.set()
        run.status = "paused"
        db.commit()
        emit(db, run.project_id, run.id, "run_status", "Run paused.", status="paused")

    def resume(self, db, run: Run) -> Run:
        """Continue a paused run; for a stopped / interrupted / waiting run, start a new run that picks up what is left."""
        ctl = self._ctl.get(run.id)
        if run.status == "paused" and ctl is not None and ctl.thread and ctl.thread.is_alive():
            ctl.paused.clear()
            run.status = "running"
            db.commit()
            emit(db, run.project_id, run.id, "run_status", "Run resumed.", status="running")
            return run
        if run.status in ("paused", "stopped", "failed", "waiting"):
            if run.status == "paused":  # thread is gone (server restarted)
                run.status = "stopped"
                db.commit()
            return self.start(db, run.project_id, run.use_llm)
        raise ValueError(f"A {run.status} run cannot be resumed.")

    def stop(self, db, run: Run) -> None:
        ctl = self._ctl.get(run.id)
        if run.status not in ACTIVE:
            raise ValueError("This run is not active.")
        if ctl is not None:
            ctl.stopped.set()
            ctl.paused.clear()
        else:  # no thread (server restarted): just close it
            run.status, run.finished_at = "stopped", datetime.now(timezone.utc)
            db.commit()
            emit(db, run.project_id, run.id, "run_status", "Run stopped.", status="stopped")


manager = RunManager()


def mark_interrupted_runs() -> None:
    """At startup, runs left 'running'/'paused' by a previous server process cannot continue."""
    with SessionLocal() as db:
        for run in db.find(Run, {"status": {"$in": list(ACTIVE)}}):
            run.status, run.finished_at = "stopped", datetime.now(timezone.utc)
            emit(db, run.project_id, run.id, "run_status", "Run was interrupted by a server restart.", status="stopped")
        db.commit()


# --------------------------------------------------------------------------------------------- the run itself

def _next_step_no(db, project_id: int) -> int:
    return (db.max(Step, "step_no", {"project_id": project_id}) or 0) + 1


def _primary_key(columns: list) -> str | None:
    for c in columns:
        if c.is_key and c.name == f"{c.table}_id":
            return c.name
    return next((c.name for c in columns if c.is_key), None)


def _step_message(it: dict, action: str) -> str:
    t = it["target"]
    ref = f"{t.table}.{t.name}"
    top = it["src_top"]
    score = f"{it['top_score']:.2f}"
    if it.get("by_rule"):
        verb = "Accepted" if action == ACCEPT else "Rejected"
        return f"{verb} {ref}" + (f" ← {top}" if action == ACCEPT else ": no source column") + f" — {it['decision'].reason}"
    if action in (ACCEPT, AUTO_ACCEPT):
        suffix = " (auto, question budget exhausted)" if action == AUTO_ACCEPT else ""
        return f"Accepted {ref} ← {top} (score {score}, matchers agree){suffix}"
    if action in (REJECT, AUTO_REJECT):
        return f"Rejected {ref}: no good source column (best {top or 'none'}, score {score})"
    return f"Needs your decision: {ref} — best guess {top} (score {score}). {it['decision'].reason}"


def execute_run(run_id: int, ctl: RunController) -> None:
    db = SessionLocal()
    run = db.get(Run, run_id)
    pid = run.project_id
    try:
        project = db.get(Project, pid)
        cfg = effective_settings(db, project.params)
        sources = [s for s in (db.get(Source, sid) for sid in project.source_ids) if s]
        if not sources:
            raise ValueError("The project has no sources.")
        targets = load_global_columns(project.global_tables or None, None, cfg.sample_values)
        if not targets:
            raise ValueError("No global columns found for this project.")
        emit(db, pid, run_id, "run_status", f"Run started: {len(targets)} global columns × {len(sources)} source(s).", status="running")

        # What is already settled (accepted / rejected / waiting for the user) is not redone
        settled = {
            (s.payload.get("source_id"), s.payload.get("global_table"), s.payload.get("global_column"))
            for s in db.find(Step, {"project_id": pid, "type": "map_column", "status": {"$ne": "reverted"}})
        }
        rules = load_rules(db, pid)
        llm_log: list[dict] = []  # LLM call records from worker threads; written out by this thread
        reranker = make_reranker(db, cfg, pid, run.use_llm, sink=llm_log)
        matchers = {m: MATCHER_CLASSES[m]() for m in active_matchers(cfg.weights)}

        # --- phase 1: profile, then score every pending column (several at a time) ---------------------------------
        items: list[dict] = []
        src_cols: dict[int, list] = {}
        jobs: list[tuple] = []
        for s in sources:
            ctl.checkpoint()
            if not db.count(Profile, {"source_id": s.id}):
                emit(db, pid, run_id, "log", f"Profiling source {s.name}…")
                n = profile_source(db, s, cfg.sample_values)
                emit(db, pid, run_id, "log", f"Profiled {n} columns of {s.name}.")
            src_cols[s.id] = load_source_columns(db, s, cfg.sample_values)
            jobs += [(s, t) for t in targets if (s.id, t.table, t.name) not in settled]

        def score(job: tuple) -> dict:
            s, target = job
            r = match_one(target, src_cols[s.id], cfg, matchers, reranker, rules_for(rules, s.id, target.table, target.name))
            r.update(target=target, source=s, source_id=s.id)
            r["priority"] = question_priority(target.is_key, r["top_score"], r["decision"].disagreement)
            r["src_top"] = (f"{src_cols[s.id][r['top_idx']].table}.{src_cols[s.id][r['top_idx']].name}"
                            if r["top_idx"] is not None else None)
            return r

        workers = max(1, env.agent_workers)
        done = 0
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for start in range(0, len(jobs), workers * 2):  # small batches: pause / stop take effect between them
                ctl.checkpoint()
                batch = jobs[start : start + workers * 2]
                for fut in as_completed([pool.submit(score, j) for j in batch]):
                    r = fut.result()
                    while llm_log:
                        db.add(LlmCall(**llm_log.pop(0)))
                    done += 1
                    t = r["target"]
                    emit(db, pid, run_id, "log", f"Scored {t.table}.{t.name} against {r['source'].name} ({done}/{len(jobs)})")
                    items.append(r)
        db.commit()

        # --- budget: questions already asked for a source count against its budget ------------------------------
        for s in sources:
            used = db.count(Question, {"project_id": pid, "source_id": s.id})
            remaining = None if cfg.question_budget is None else max(0, cfg.question_budget - used)
            apply_budget([i for i in items if i["source_id"] == s.id], remaining, cfg.tau_low)

        # --- phase 2: record steps, keys first -------------------------------------------------------------------
        items.sort(key=lambda it: (not it["target"].is_key, -it["priority"], it["target"].table, it["target"].name))
        pks = {t.table: _primary_key([c for c in targets if c.table == t.table]) for t in targets}
        # key steps that survived earlier reverts still count as dependencies for steps re-created now
        key_steps: dict[tuple[int, str], int] = {}
        for st in db.find(Step, {"project_id": pid, "type": "map_column", "status": {"$ne": "reverted"}}):
            p = st.payload
            if pks.get(p.get("global_table")) == p.get("global_column"):
                key_steps[(p.get("source_id"), p.get("global_table"))] = st.step_no
        for it in items:
            ctl.checkpoint()
            time.sleep(env.agent_step_delay)
            d, t, s = it["decision"], it["target"], it["source"]
            res = persist_item(db, project, it, src_cols[s.id])
            db.flush()  # the result and its candidates get their ids
            delete_results(db, {"project_id": pid, "source_id": s.id, "global_table": t.table, "global_column": t.name,
                                "id": {"$ne": res.id}})
            cands = sorted(db.find(Candidate, {"result_id": res.id}), key=candidate_order)
            top = next((c for c in cands if c.is_top), None)
            step_no = _next_step_no(db, pid)
            pk = pks.get(t.table)
            dep = key_steps.get((s.id, t.table))
            depends = [dep] if dep and pk != t.name else []
            status = {ACCEPT: "accepted", AUTO_ACCEPT: "accepted", REJECT: "rejected", AUTO_REJECT: "rejected", ASK: "asked"}[d.action]
            mapped = d.action in (ACCEPT, AUTO_ACCEPT)
            step = Step(
                project_id=pid, run_id=run_id, step_no=step_no, type="map_column", status=status,
                message=_step_message(it, d.action), depends_on=depends,
                payload={"source_id": s.id, "source": s.name, "global_table": t.table, "global_column": t.name,
                         "source_table": top.source_table if (top and (mapped or d.action == ASK)) else None,
                         "source_column": top.source_column if (top and (mapped or d.action == ASK)) else None,
                         "action": d.action, "score": it["top_score"], "actor": "agent", "result_id": res.id,
                         "rule_ids": it["rule_ids"] if it["by_rule"] else []},
            )
            db.add(step)
            db.flush()
            evidence = {
                "action": d.action, "reason": d.reason, "disagreement": d.disagreement, "combined": it["top_score"],
                "scores": top.scores if top else None, "rationale": top.rationale if top else None,
                "llm_used": res.llm_used,
                "thresholds": {"tau_high": cfg.tau_high, "tau_low": cfg.tau_low, "budget": cfg.question_budget},
                "top_candidates": [{"column": f"{c.source_table}.{c.source_column}", "combined": c.combined}
                                   for c in cands[:3]],
            }
            db.add(Decision(
                project_id=pid, step_id=step.id, outcome={ACCEPT: "accept", AUTO_ACCEPT: "accept", REJECT: "reject",
                                                           AUTO_REJECT: "reject", ASK: "ask"}[d.action],
                actor="agent", global_table=t.table, global_column=t.name, source_id=s.id,
                source_table=top.source_table if (top and mapped) else None,
                source_column=top.source_column if (top and mapped) else None, reason=d.reason, evidence=evidence,
            ))
            if pk == t.name:
                key_steps[(s.id, t.table)] = step_no
            question = None
            if d.action == ASK:
                question = Question(project_id=pid, run_id=run_id, step_id=step.id, result_id=res.id, source_id=s.id,
                                    priority=it["priority"])
                db.add(question)
            db.commit()
            emit(db, pid, run_id, "step", step.message, status=status, step_no=step_no,
                 payload={"global": f"{t.table}.{t.name}", "source": s.name, "depends_on": depends})
            if question is not None:
                emit(db, pid, run_id, "question", f"Question for {t.table}.{t.name}", status="asked", step_no=step_no,
                     payload={"question_id": question.id})

        open_n = db.count(Question, {"project_id": pid, "status": "open"})
        run.status = "waiting" if open_n else "completed"
        run.finished_at = datetime.now(timezone.utc) if not open_n else None
        db.commit()
        emit(db, pid, run_id, "run_status",
             f"Run finished with {open_n} open question(s)." if open_n else "Run completed.", status=run.status)
    except Stopped:
        db.rollback()
        run.status, run.finished_at = "stopped", datetime.now(timezone.utc)
        db.commit()
        emit(db, pid, run_id, "run_status", "Run stopped.", status="stopped")
    except Exception as e:  # keep the app alive; show the problem in the feed
        db.rollback()
        run.status, run.error, run.finished_at = "failed", str(e)[:500], datetime.now(timezone.utc)
        db.commit()
        emit(db, pid, run_id, "error", f"Run failed: {str(e).splitlines()[0] if str(e) else type(e).__name__}", status="failed")
        traceback.print_exc()
    finally:
        db.close()
