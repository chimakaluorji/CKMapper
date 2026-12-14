"""Runtime settings stored in the MongoDB `settings` collection (API keys are NOT here: they live only in backend/.env)."""
from pydantic import BaseModel, Field, model_validator
from app.config import settings as env
from app.models import SettingRow
from app.store import Session

MATCHERS = ("name", "meaning", "values")


class AppSettings(BaseModel):
    llm_provider: str = Field(default_factory=lambda: env.llm_provider, pattern="^(anthropic|openai|openrouter|stub)$")
    llm_model: str = Field(default_factory=lambda: env.llm_model, min_length=1)
    tau_high: float = Field(0.70, ge=0, le=1)
    tau_low: float = Field(0.30, ge=0, le=1)
    top_k: int = Field(10, ge=1, le=50)
    question_budget: int | None = Field(None, ge=0)  # None = no limit (the default); set a number in Settings to cap it
    sample_values: int = Field(100, ge=0, le=1000)
    temperature: float = Field(0.0, ge=0, le=1)
    disagreement_rule: bool = True
    llm_cache: bool = True  # reuse stored replies for identical requests (reproducible, no repeat cost)
    weights: dict[str, float] = Field(default_factory=lambda: {m: 1.0 for m in MATCHERS})
    price_in_per_mtok: float = Field(0.0, ge=0)   # USD per million input tokens (set by you; used for cost)
    price_out_per_mtok: float = Field(0.0, ge=0)  # USD per million output tokens

    @model_validator(mode="after")
    def _check(self):
        if self.tau_low >= self.tau_high:
            raise ValueError("tau_low must be smaller than tau_high")
        if set(self.weights) != set(MATCHERS) or any(w < 0 for w in self.weights.values()):
            raise ValueError(f"weights must contain {', '.join(MATCHERS)} with values >= 0")
        return self


# Parameters a project may override
PROJECT_PARAMS = ("tau_high", "tau_low", "top_k", "question_budget", "sample_values",
                  "disagreement_rule", "weights")


def load_settings(db: Session) -> AppSettings:
    rows = {r.key: r.value for r in db.find(SettingRow)}
    return AppSettings(**rows)


def save_settings(db: Session, new: AppSettings) -> None:
    for key, value in new.model_dump().items():
        row = db.get(SettingRow, key)
        if row is None:
            db.add(SettingRow(key=key, value=value))
        else:
            row.value = value
    db.commit()


def effective_settings(db: Session, project_params: dict | None) -> AppSettings:
    """Global settings with the project's overrides applied (invalid combinations are rejected)."""
    base = load_settings(db).model_dump()
    for k, v in (project_params or {}).items():
        if k in PROJECT_PARAMS and (v is not None or k == "question_budget"):
            base[k] = v
    return AppSettings(**base)
