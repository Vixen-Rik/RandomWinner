"""Aroma Shopping — приложение розыгрышей. Точка входа FastAPI."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pathlib import Path

from .config import settings
from .database import init_db, SessionLocal
from .services.backup import create_backup
from .routers import auth, raffles, participants, draws, io_routes, system

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("aroma.raffle")

scheduler = None


def _auto_backup_job():
    db = SessionLocal()
    try:
        rec = create_backup(db, kind="auto", note="Автоматическое резервное копирование по расписанию")
        logger.info("Автобэкап создан: %s", rec.filename)
    except Exception:
        logger.exception("Ошибка автоматического резервного копирования")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global scheduler
    init_db()
    logger.info("База данных инициализирована: %s", settings.DATABASE_URL)
    if settings.AUTO_BACKUP_INTERVAL_MINUTES > 0:
        try:
            from apscheduler.schedulers.background import BackgroundScheduler
            scheduler = BackgroundScheduler(daemon=True)
            scheduler.add_job(_auto_backup_job, "interval",
                              minutes=settings.AUTO_BACKUP_INTERVAL_MINUTES,
                              id="auto_backup")
            scheduler.start()
            logger.info("Планировщик автобэкапа запущен (каждые %s мин)",
                        settings.AUTO_BACKUP_INTERVAL_MINUTES)
        except Exception:
            logger.exception("Не удалось запустить планировщик автобэкапа")
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


app = FastAPI(title=settings.APP_NAME, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(raffles.router)
app.include_router(participants.router)
app.include_router(draws.router)
app.include_router(io_routes.router)
app.include_router(system.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "app": settings.APP_NAME}


# Статика фронтенда (сборка vite → frontend/dist)
FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        frontend_root = FRONTEND_DIST.resolve()
        file = (frontend_root / full_path).resolve()
        try:
            file.relative_to(frontend_root)
        except ValueError:
            # Never serve files outside the built frontend directory.
            raise HTTPException(status_code=404, detail="Страница не найдена.")

        if full_path and file.is_file():
            return FileResponse(file)
        return FileResponse(frontend_root / "index.html")
