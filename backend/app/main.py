import asyncio
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pymongo.errors import ConnectionFailure, ExecutionTimeout, ServerSelectionTimeoutError

from app.agent.events import broadcaster
from app.agent.orchestrator import mark_interrupted_runs
from app.api import auth, evaluation, mappings, projects, provenance, questions, runs, schemas, sources
from app.loader import service as _loader_service  # noqa: F401  (registers the load revert hook)
from app.api import settings as settings_api
from app.auth.security import seed_admin
from app.config import settings
from app.db import SessionLocal
from app.store import ensure_indexes


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.jwt_secret == "change-me-to-a-long-random-string":
        print("WARNING: JWT_SECRET in backend/.env is the example value. Set a long random string before real use.")
    ensure_indexes()
    with SessionLocal() as db:
        seed_admin(db)
    mark_interrupted_runs()
    broadcaster.attach_loop(asyncio.get_running_loop())
    yield


app = FastAPI(title="CKMapper API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.exception_handler(ExecutionTimeout)
@app.exception_handler(ConnectionFailure)
@app.exception_handler(ServerSelectionTimeoutError)
async def database_busy(_: Request, exc: Exception):
    """Database unreachable or out of connections: say so plainly instead of a bare 500."""
    return JSONResponse(status_code=503, content={"detail": "The database is busy or unreachable. Try again in a moment."})


api = APIRouter(prefix="/api")


@api.get("/health")
def health():
    return {"status": "ok"}


api.include_router(auth.router)
api.include_router(schemas.router)
api.include_router(sources.router)
api.include_router(settings_api.router)
api.include_router(projects.router)
api.include_router(runs.router)
api.include_router(questions.router)
api.include_router(provenance.router)
api.include_router(mappings.router)
api.include_router(evaluation.router)
app.include_router(api)
app.include_router(runs.ws_router)
