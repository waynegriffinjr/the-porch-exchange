# /app/main.py
# Module 5 Project — AI Needs Manager API
#

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import rag
from app.config import settings
from app.database import Base, SessionLocal, add_board_columns, engine, rename_legacy_tasks_table

log_dir = Path(__file__).resolve().parent.parent
log_file = log_dir / "need_activity.log"

logging.basicConfig(
    filename=str(log_file),
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


from app.exceptions import APIException
from app.models import skill as _skill_model  # noqa: F401  (registers table)
from app.routers import auth, board, needs, skills
from app.routers import rag as rag_router
from app.seed import seed_demo_data

tags_metadata = [
    {
        "name": "Authentication",
        "description": "Register, log in, and view your profile. Protected endpoints require a Bearer token.",
    },
    {"name": "Needs", "description": "Create and manage your own needs."},
    {"name": "Needs Board", "description": "Public needs board and skill matching."},
    {"name": "Skills", "description": "Skills you can offer your neighbors."},
    {"name": "Documents", "description": "Ask questions about indexed community documents (RAG)."},
    {"name": "Health", "description": "Service status."},
]

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Load demo neighbors and index the community documents when the server starts."""
    if settings.SEED_DEMO_DATA:
        with SessionLocal() as db:
            seed_demo_data(db)
    if settings.INGEST_ON_STARTUP:
        try:
            rag.ingest_docs(rag_router.get_collection())
        except Exception:
            logger.exception("Document ingestion on startup failed")
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Community Needs Dashboard API",
    description="""
    A needs management API with JWT authentication, Pydantic validation,
    SQLAlchemy persistence, and a RAG question-answering endpoint over
    community documents (ChromaDB + Ollama).

    ## Quick Start
    1. Register at `POST /auth/register`
    2. Copy the `access_token` from the response
    3. Click **Authorize** above and paste the token
    4. Start creating and managing needs!
    """,
    version="1.0.0",
    openapi_tags=tags_metadata,
)

@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)

    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"

    return response

@app.exception_handler(APIException)
async def api_exception_handler(request: Request, exc: APIException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.message, "error": {"code": exc.code, "message": exc.message}},
    )


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8501", "http://127.0.0.1:8501"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

rename_legacy_tasks_table()
add_board_columns()
Base.metadata.create_all(bind=engine)


app.include_router(auth.router, prefix="/auth", tags=["Authentication"])
app.include_router(auth.users_router, prefix="/users", tags=["Authentication"])

app.include_router(needs.router, prefix="/needs", tags=["Needs"])
app.include_router(board.router, prefix="/board", tags=["Needs Board"])
app.include_router(skills.router, prefix="/skills", tags=["Skills"])
app.include_router(rag_router.router)


@app.get("/", tags=["Health"])
def health_check():
    """Health check endpoint."""
    return {
        "status": "ok",
        "message": "Community Needs Dashboard API is running",
        "model": settings.MODEL_NAME,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
