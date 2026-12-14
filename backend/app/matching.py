"""Matching pipeline: profile -> 3 matchers -> combine -> shortlist -> LLM rerank -> deferral policy -> store."""
from app.combiner import active_matchers, combine
from app.deferral import ACCEPT, REJECT, Decision, decide, matchers_disagree
from app.llm.providers import CachedProvider, ProviderUnavailable, get_provider
from app.llm.rerank import RerankOutcome, Reranker
from app.matchers import ColumnInfo, MeaningMatcher, NameMatcher, ValuesMatcher
from app.models import Candidate, LlmCall, MatchResult, Profile, Project, Source
from app.profiler import profile_table
from app.rules.engine import RuleSet
from app.schemas.catalog import count_rows, list_tables
from app.schemas.util import GLOBAL_SCHEMA
from app.settings_store import AppSettings
from app.store import Session

MATCHER_CLASSES = {"name": NameMatcher, "meaning": MeaningMatcher, "values": ValuesMatcher}


def load_source_columns(db: Session, source: Source, n_samples: int) -> list[ColumnInfo]:
    profiles = {
        (p.table_name, p.column_name): p.profile
        for p in db.find(Profile, {"source_id": source.id})
    }
    cols: list[ColumnInfo] = []
    for t in list_tables(source.schema_name):
        for c in t["columns"]:
            prof = profiles.get((t["table"], c["name"]))
            cols.append(ColumnInfo(
                table=t["table"], name=c["name"], data_type=c["data_type"], description=c["description"],
                is_key=c["is_key"], profile=prof, samples=(prof or {}).get("samples", [])[:n_samples],
            ))
    return cols


def load_global_columns(tables: list[str] | None, only: str | None, n_samples: int) -> list[ColumnInfo]:
    """Global columns; profiled only if the table already holds rows (usually targets are empty)."""
    cols: list[ColumnInfo] = []
    for t in list_tables(GLOBAL_SCHEMA):
        if tables and t["table"] not in tables:
            continue
        n = count_rows(GLOBAL_SCHEMA, t["table"])
        profs = profile_table(GLOBAL_SCHEMA, t["table"], t["columns"], n_samples) if n else {}
        for c in t["columns"]:
            ref = f"{t['table']}.{c['name']}"
            if only and ref != only:
                continue
            prof = profs.get(c["name"])
            cols.append(ColumnInfo(
                table=t["table"], name=c["name"], data_type=c["data_type"], description=c["description"],
                is_key=c["is_key"], profile=prof, samples=(prof or {}).get("samples", [])[:n_samples],
            ))
    return cols


def make_reranker(db: Session, cfg: AppSettings, project_id: int | None, use_llm: bool,
                  sink: list | None = None) -> Reranker:
    """`sink`: when several columns are scored in parallel, LLM call records are appended here (thread-safe) and
    the owner of the database session writes them out; without a sink they are written immediately."""
    def log(row: dict) -> None:
        if sink is not None:
            sink.append({"project_id": project_id, **row})
            return
        db.add(LlmCall(project_id=project_id, **row))

    provider, note = None, None
    if use_llm:
        try:
            provider = get_provider(cfg.llm_provider)
            if cfg.llm_cache:
                provider = CachedProvider(provider)
        except ProviderUnavailable as e:
            note = str(e)
    else:
        note = "LLM rerank switched off for this run; kept score order"
    return Reranker(provider, cfg.llm_model, cfg.temperature, cfg.sample_values,
                    cfg.price_in_per_mtok, cfg.price_out_per_mtok, log, unavailable_note=note)


def match_one(target: ColumnInfo, sources: list[ColumnInfo], cfg: AppSettings, matchers: dict, reranker: Reranker,
              rs: RuleSet | None = None):
    """Score one global column against one source's columns. Returns the data to store plus the decision.

    `rs` holds the learned rules for this column: avoided candidates are dropped, a 'prefer' / 'forbid' rule decides
    without asking, and 'note' rules go to the LLM as guidance.
    """
    rs = rs or RuleSet()
    active = active_matchers(cfg.weights)
    scored: list[dict[str, float]] = [dict() for _ in sources]
    for m in active:
        for i, s in enumerate(matchers[m].score(target, sources)):
            scored[i][m] = s
    avoided = {i for i, s in enumerate(sources) if (s.table, s.name) in rs.avoid}
    for i in avoided:
        scored[i] = {m: 0.0 for m in active}
    combined = [combine(s, cfg.weights) for s in scored]
    order = [i for i in sorted(range(len(sources)), key=lambda i: (-combined[i], i)) if i not in avoided]
    short = order[: cfg.top_k]

    preferred = next((i for i, s in enumerate(sources) if rs.prefer == (s.table, s.name) and i not in avoided), None)
    if preferred is not None and preferred not in short:
        short = [preferred] + short[: cfg.top_k - 1]
    cands = [{"id": i, "info": sources[i], "scores": scored[i], "combined": combined[i]} for i in short]

    rule_decision = None
    if rs.forbid:
        outcome = RerankOutcome(order=short, used_llm=False, note="decided by a learned rule")
        rule_decision = Decision(REJECT, f"learned rule #{rs.forbid_id}: this column has no source column")
    elif preferred is not None:
        outcome = RerankOutcome(order=[preferred] + [i for i in short if i != preferred], used_llm=False,
                                note="decided by a learned rule")
        rule_decision = Decision(ACCEPT, f"learned rule #{rs.prefer_id}: use {sources[preferred].table}.{sources[preferred].name}")
    elif short and decide(short[0], combined[short[0]], scored, active, cfg.tau_high, cfg.tau_low,
                          cfg.disagreement_rule).action == ACCEPT:
        # Clear case: score >= tau_high and every matcher agrees, so the decision is "accept" whatever the LLM says.
        # Skip the call (cascade: only uncertain columns go to the LLM).
        outcome = RerankOutcome(order=[c["id"] for c in cands], used_llm=False,
                                note="clear match (score >= tau_high, matchers agree); LLM skipped")
    elif short and (combined[short[0]] >= cfg.tau_low or matchers_disagree(scored, active)):
        # Skip the LLM when nothing plausible is on the shortlist and the matchers do not disagree
        outcome = reranker.rerank(target, cands, guidance=rs.notes)
    else:
        outcome = RerankOutcome(order=[c["id"] for c in cands], used_llm=False, note="below tau_low; LLM skipped")

    top_idx = outcome.order[0] if outcome.order else None
    top_score = combined[top_idx] if top_idx is not None else 0.0
    decision = rule_decision or decide(top_idx, top_score, scored, active, cfg.tau_high, cfg.tau_low, cfg.disagreement_rule)
    return {
        "scored": scored, "combined": combined, "short": short, "outcome": outcome,
        "top_idx": top_idx, "top_score": top_score, "decision": decision, "rule_ids": rs.ids,
        "by_rule": rule_decision is not None,
    }


def delete_results(db: Session, filt: dict) -> int:
    """Delete match results and their candidates (MongoDB has no cascading foreign keys)."""
    ids = [r.id for r in db.find(MatchResult, filt)]
    if ids:
        db.delete_many(Candidate, {"result_id": {"$in": ids}})
        db.delete_many(MatchResult, {"id": {"$in": ids}})
    return len(ids)


def persist_item(db: Session, project: Project, it: dict, src_list: list[ColumnInfo]) -> MatchResult:
    """Store one matched global column (outcome + ranked candidates). The caller commits."""
    d: Decision = it["decision"]
    out: RerankOutcome = it["outcome"]
    res = MatchResult(
        project_id=project.id, source_id=it["source_id"], global_table=it["target"].table,
        global_column=it["target"].name, is_key=it["target"].is_key, action=d.action, reason=d.reason,
        disagreement=d.disagreement, priority=it["priority"], llm_used=out.used_llm,
    )
    db.add(res)
    db.flush()
    score_rank = {i: r for r, i in enumerate(sorted(range(len(src_list)), key=lambda i: (-it["combined"][i], i)), 1)}
    for rank, idx in enumerate(out.order, start=1):
        sc = src_list[idx]
        db.add(Candidate(
            result_id=res.id, source_table=sc.table, source_column=sc.name, scores=it["scored"][idx],
            combined=it["combined"][idx], rank=score_rank[idx],
            llm_rank=rank if out.used_llm else None, rationale=out.rationales.get(idx), is_top=(rank == 1),
        ))
    return res
