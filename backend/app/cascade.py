"""Deleting a project or a source together with everything that belongs to it.

PostgreSQL did this with ON DELETE CASCADE / SET NULL foreign keys; MongoDB has no foreign keys, so the same rules
are written out here.
"""
from app.matching import delete_results
from app.models import (Decision, Event, LlmCall, Load, MappingRule, Profile, Project, Question, RevertEvent, Rule, Run,
                        Source, Step)
from app.store import Session

_BY_PROJECT = (Question, Decision, Event, Step, Run, Rule, RevertEvent, Load, MappingRule)


def delete_project(db: Session, project: Project) -> None:
    pid = project.id
    delete_results(db, {"project_id": pid})
    for model in _BY_PROJECT:
        db.delete_many(model, {"project_id": pid})
    db.update_many(LlmCall, {"project_id": pid}, {"$set": {"project_id": None}})  # keep the cost history
    db.delete(project)
    db.commit()


def delete_source(db: Session, source: Source) -> None:
    sid = source.id
    delete_results(db, {"source_id": sid})
    for model in (Profile, Question, Decision, MappingRule, Rule):
        db.delete_many(model, {"source_id": sid})
    db.delete(source)
    db.commit()
