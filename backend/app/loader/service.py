"""Mapping rules and loads as app-level objects: steps, load history, revert integration."""
from datetime import datetime, timezone

from app.agent.events import emit
from app.loader.engine import LoadError, column_info, delete_load_rows, run_load
from app.loadgen import ColMap, build_pipeline
from app.models import Load, MappingRule, Project, Run, Source, Step
from app.revert.engine import STEP_REVERTERS
from app.schemas.util import GLOBAL_SCHEMA
from app.store import Session


class LoadConflict(Exception):
    pass


def _cols(rule: MappingRule) -> list[ColMap]:
    return [ColMap(c["global_column"], c["source_column"], c["global_type"], c["source_type"], c.get("nullable", True))
            for c in rule.columns]


def sync_rules(db: Session, project: Project) -> list[MappingRule]:
    """Rebuild the project's mapping rules from its currently accepted column steps (reverted steps drop out)."""
    live = db.find(Step, {"project_id": project.id, "type": "map_column", "status": "accepted"})
    groups: dict[tuple[int, str, str], list[Step]] = {}
    for st in live:
        p = st.payload
        if p.get("source_table") and p.get("source_column"):
            groups.setdefault((p["source_id"], p["global_table"], p["source_table"]), []).append(st)

    existing = {(r.source_id, r.global_table, r.source_table): r
                for r in db.find(MappingRule, {"project_id": project.id})}
    for key, sts in groups.items():
        source_id, gtable, stable = key
        source = db.get(Source, source_id)
        if source is None:
            continue
        ginfo = column_info(GLOBAL_SCHEMA, gtable)
        sinfo = column_info(source.schema_name, stable)
        columns = []
        for st in sorted(sts, key=lambda s: s.step_no):
            gc, sc = st.payload["global_column"], st.payload["source_column"]
            if gc not in ginfo or sc not in sinfo:
                continue  # the schema changed since the step was accepted
            columns.append({"global_column": gc, "source_column": sc, "global_type": ginfo[gc][0],
                            "source_type": sinfo[sc][0], "nullable": ginfo[gc][1], "step_no": st.step_no,
                            "actor": st.payload.get("actor"), "score": st.payload.get("score")})
        if not columns:
            continue
        cm = [ColMap(c["global_column"], c["source_column"], c["global_type"], c["source_type"], c["nullable"]) for c in columns]
        pipeline = build_pipeline(GLOBAL_SCHEMA, gtable, source.schema_name, stable, cm)
        rule = existing.pop(key, None)
        if rule is None:
            db.add(MappingRule(project_id=project.id, source_id=source_id, global_table=gtable, source_table=stable,
                               columns=columns, pipeline=pipeline))
        else:
            rule.columns, rule.pipeline, rule.updated_at = columns, pipeline, datetime.now(timezone.utc)
    for stale in existing.values():
        db.delete(stale)
    db.commit()
    return db.find(MappingRule, {"project_id": project.id}, sort=[("global_table", 1), ("source_table", 1)])


def live_load(db: Session, rule_id: int) -> Load | None:
    return db.first(Load, {"rule_id": rule_id, "status": "ok"}, sort=[("id", -1)])


def execute_rule(db: Session, project: Project, rule: MappingRule) -> Load:
    """Run one rule as a load step. Raises LoadConflict if it is already loaded (revert that load first)."""
    existing = live_load(db, rule.id)
    if existing is not None:
        raise LoadConflict(f"{rule.global_table} from {rule.source_table} is already loaded (step {existing.step_id}); "
                           "revert that load first.")
    source = db.get(Source, rule.source_id)
    latest = db.first(Run, {"project_id": project.id}, sort=[("id", -1)])
    run_id = latest.id if latest else None

    next_no = (db.max(Step, "step_no", {"project_id": project.id}) or 0) + 1
    step = Step(project_id=project.id, run_id=run_id, step_no=next_no, type="load", status="running",
                message=f"Loading {rule.global_table} from {source.name}.{rule.source_table}…",
                depends_on=sorted({c["step_no"] for c in rule.columns}),
                payload={"rule_id": rule.id, "source_id": source.id, "global_table": rule.global_table,
                         "source_table": rule.source_table, "action": "load"})
    db.add(step)
    db.commit()  # the step's database id is the load_step_id written into every loaded row
    load_step_id = step.id
    emit(db, project.id, run_id, "step", step.message, status="running", step_no=step.step_no)

    load = Load(project_id=project.id, rule_id=rule.id, step_id=step.id, load_step_id=load_step_id,
                global_table=rule.global_table, source_table=rule.source_table, status="ok")
    try:
        load.rows = run_load(GLOBAL_SCHEMA, rule.global_table, source.schema_name, rule.source_table, _cols(rule),
                             load_step_id)
        step.status = "accepted"
        step.message = (f"Loaded {load.rows} rows into {rule.global_table} from {source.name}.{rule.source_table} "
                        f"(load_step_id {load_step_id})")
    except LoadError as e:
        load.status, load.error, load.violations = "failed", str(e), e.violations
        step.status, step.message = "failed", f"Load into {rule.global_table} failed: {e}"
    step.payload = {**step.payload, "load_step_id": load_step_id, "rows": load.rows}
    db.add(load)
    db.commit()
    emit(db, project.id, run_id, "step", step.message, status=step.status, step_no=step.step_no,
         payload={"load_id": load.id, "rows": load.rows})
    return load


def revert_load(db: Session, step: Step) -> None:
    """Called by the revert engine: delete exactly this load's documents, then mark the load reverted (saved when the
    revert commits)."""
    load = db.first(Load, {"step_id": step.id})
    if load is None:
        return
    deleted = 0
    if load.status == "ok":
        deleted = delete_load_rows(GLOBAL_SCHEMA, load.global_table, load.load_step_id)
    load.status, load.rows_deleted, load.reverted_at = "reverted", deleted, datetime.now(timezone.utc)
    step.payload = {**step.payload, "rows_deleted": deleted}


STEP_REVERTERS["load"] = revert_load
