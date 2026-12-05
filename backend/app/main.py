"""FastAPI application entrypoint for InterviewFlow."""

from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.config import get_settings
from app.database import SessionLocal, engine
from app.models import Base
from app.routers import auth, availability, booking, candidates, dashboard, feedback, interviews, panel
from app.scheduler.reminder_scheduler import start_scheduler, stop_scheduler
from app.seed import seed_database

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    # Ensure schema exists if running directly without prior alembic upgrade (safe no-op if migrated)
    Base.metadata.create_all(bind=engine)

    if settings.AUTO_SEED_SAMPLE_DATA:
        db = SessionLocal()
        try:
            res = seed_database(db, reset=False)
            if res.get("seeded"):
                logger.info("Auto-seeded sample data: %s", res)
        finally:
            db.close()

    start_scheduler()
    yield
    stop_scheduler()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="InterviewFlow API",
        description="Interview Scheduling, Self-Service Booking, Calendar Invites & Independent Feedback Platform",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register API routers
    app.include_router(auth.router)
    app.include_router(availability.router)
    app.include_router(candidates.router)
    app.include_router(booking.router)
    app.include_router(interviews.router)
    app.include_router(feedback.router)
    app.include_router(dashboard.router)
    app.include_router(panel.router)

    @app.get("/api/health", tags=["System"])
    def health_check():
        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False
        finally:
            db.close()
        return {
            "status": "healthy" if db_ok else "degraded",
            "database": "connected" if db_ok else "disconnected",
            "timezone": settings.TIMEZONE,
            "mailpit_ui": "http://localhost:8025",
        }

    # Frontend serving
    frontend_dir: Path = settings.resolved_frontend_dir
    if frontend_dir.exists():
        for subdir in ("css", "js", "assets"):
            sub_path = frontend_dir / subdir
            if sub_path.exists():
                app.mount(f"/{subdir}", StaticFiles(directory=str(sub_path)), name=subdir)

        def _serve_page(rel_path: str) -> FileResponse:
            target = frontend_dir / rel_path
            if not target.exists():
                raise HTTPException(status_code=404, detail=f"Page {rel_path} not found")
            return FileResponse(str(target))

        @app.get("/", include_in_schema=False)
        def index_page():
            return _serve_page("index.html")

        @app.get("/login", include_in_schema=False)
        @app.get("/login.html", include_in_schema=False)
        def login_page():
            return _serve_page("login.html")

        @app.get("/recruiter", include_in_schema=False)
        @app.get("/pages/recruiter.html", include_in_schema=False)
        def recruiter_page():
            return _serve_page("pages/recruiter.html")

        @app.get("/interviewer", include_in_schema=False)
        @app.get("/pages/interviewer.html", include_in_schema=False)
        def interviewer_page():
            return _serve_page("pages/interviewer.html")

        @app.get("/candidate", include_in_schema=False)
        @app.get("/pages/candidate.html", include_in_schema=False)
        def candidate_page():
            return _serve_page("pages/candidate.html")

        @app.get("/hiring-manager", include_in_schema=False)
        @app.get("/pages/hiring-manager.html", include_in_schema=False)
        def hiring_manager_page():
            return _serve_page("pages/hiring-manager.html")

        @app.get("/inbox", include_in_schema=False)
        @app.get("/pages/inbox.html", include_in_schema=False)
        def inbox_page():
            return _serve_page("pages/inbox.html")

        @app.get("/book/{token}", include_in_schema=False)
        def public_booking_page(token: str):
            return _serve_page("pages/book.html")

    return app


app = create_app()
