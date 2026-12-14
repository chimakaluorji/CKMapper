from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError

from app.db import get_db
from app.deps import current_user
from app.llm.providers import ProviderUnavailable, get_provider, key_status
from app.llm.rerank import call_cost
from app.models import LlmCall
from app.settings_store import AppSettings, load_settings, save_settings
from app import store
from app.store import Session, ensure_indexes

router = APIRouter(tags=["settings"], dependencies=[Depends(current_user)])

CACHED = {"purpose": {"$regex": r"\(cached\)$"}}
LIVE = {"purpose": {"$not": {"$regex": r"\(cached\)$"}}}


def usage_totals(db: Session, match: dict) -> dict:
    """Number of LLM calls and their token and cost totals for the calls matching `match`."""
    rows = db.aggregate(LlmCall, [{"$match": match}, {"$group": {
        "_id": None, "calls": {"$sum": 1}, "tokens_in": {"$sum": "$tokens_in"}, "tokens_out": {"$sum": "$tokens_out"},
        "cost": {"$sum": "$cost_usd"}}}])
    r = rows[0] if rows else {}
    return {"calls": r.get("calls", 0), "tokens_in": int(r.get("tokens_in", 0)), "tokens_out": int(r.get("tokens_out", 0)),
            "cost": float(r.get("cost", 0.0))}


def _payload(db: Session) -> dict:
    return {"settings": load_settings(db).model_dump(), "api_keys_configured": key_status()}


@router.get("/settings")
def get_settings(db: Session = Depends(get_db)):
    return _payload(db)


@router.put("/settings")
def put_settings(body: dict, db: Session = Depends(get_db)):
    try:
        new = AppSettings(**body)
    except ValidationError as e:
        raise HTTPException(422, "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()))
    save_settings(db, new)
    return _payload(db)


@router.post("/settings/test-llm")
def test_llm(db: Session = Depends(get_db)):
    """One tiny call to check the provider, key and model. Logged like any other call."""
    cfg = load_settings(db)
    try:
        provider = get_provider(cfg.llm_provider)
    except ProviderUnavailable as e:
        return {"ok": False, "error": str(e)}
    try:
        r = provider.complete("Reply with the single word OK.", "ping", cfg.llm_model, cfg.temperature, 20)
    except Exception as e:
        msg = str(e).splitlines()[0][:300]
        db.add(LlmCall(provider=provider.name, model=cfg.llm_model, purpose="test", ok=False, error=msg))
        db.commit()
        return {"ok": False, "error": msg}
    cost = call_cost(r.tokens_in, r.tokens_out, cfg.price_in_per_mtok, cfg.price_out_per_mtok)
    db.add(LlmCall(provider=provider.name, model=cfg.llm_model, purpose="test", tokens_in=r.tokens_in,
                   tokens_out=r.tokens_out, cost_usd=cost))
    db.commit()
    return {"ok": True, "reply": r.text.strip()[:100], "tokens_in": r.tokens_in, "tokens_out": r.tokens_out}


KEEP = {"users"}   # login accounts survive a reset, so you stay signed in


@router.post("/settings/reset")
def reset_everything(body: dict, db: Session = Depends(get_db)):
    """Put the database back to the state of a fresh install: drop every collection except the users (projects, runs,
    sources, the global schema and all imported rows, loads, answer keys, evaluations, LLM calls and cache, settings),
    keep only the users' id counter, and recreate the indexes. Settings fall back to their defaults."""
    if body.get("confirm") != "RESET":
        raise HTTPException(400, 'Type RESET to confirm.')
    from app.agent.orchestrator import ACTIVE, manager
    from app.models import Run
    busy = db.first(Run, {"status": {"$in": list(ACTIVE)}})
    if busy is not None:
        raise HTTPException(409, f"Run {busy.id} is {busy.status}. Stop it on the Live run page first.")
    mdb = store.mongo_db()
    dropped = []
    for name in sorted(mdb.list_collection_names()):
        if name in KEEP or name == "counters" or name.startswith("system."):
            continue
        mdb.drop_collection(name)
        dropped.append(name)
    mdb["counters"].delete_many({"_id": {"$nin": list(KEEP)}})
    manager._ctl.clear()
    ensure_indexes(mdb)
    return {"ok": True, "dropped": len(dropped), "collections": dropped}


@router.get("/llm/usage")
def llm_usage(db: Session = Depends(get_db)):
    t = usage_totals(db, LIVE)
    return {"calls": t["calls"], "cached_calls": db.count(LlmCall, CACHED), "tokens_in": t["tokens_in"],
            "tokens_out": t["tokens_out"], "cost_usd": t["cost"]}
