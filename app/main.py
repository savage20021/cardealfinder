"""FastAPI application entry point.

Run with:  uvicorn app.main:app  (or `python run.py`)
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import BASE_DIR, get_settings
from app.database import init_db
from app.scheduler import start_scheduler, stop_scheduler
from app.web.routes import router


def _setup_logging() -> None:
    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    fmt = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
    )
    root = logging.getLogger()
    root.setLevel(level)

    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)

    # Also log to a file: when the app runs at startup via pythonw there is
    # no console, so this is the only place errors would show up.
    log_path = BASE_DIR / "data" / "cardealfinder.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        log_path, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    # Quieten noisy third-party loggers
    for noisy in ("httpx", "apscheduler.executors"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    _setup_logging()
    init_db()
    start_scheduler()
    logging.getLogger(__name__).info("Car Deal Finder started")
    yield
    stop_scheduler()


app = FastAPI(title="Car Deal Finder", lifespan=lifespan)
app.mount(
    "/static",
    StaticFiles(directory=BASE_DIR / "app" / "web" / "static"),
    name="static",
)
app.include_router(router)
