"""FastAPI application entry point.

Run with:  uvicorn app.main:app  (or `python run.py`)
"""

from __future__ import annotations

import ipaddress
import logging
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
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


def _is_trusted_host(host_header: str) -> bool:
    """Allow localhost and IP-literal hosts; reject DNS names.

    Blocks DNS-rebinding (a malicious page on attacker.example resolving
    to 127.0.0.1 still arrives with the attacker's name in the Host
    header) while keeping localhost, Docker, and LAN-by-IP access working.
    """
    if not host_header:
        return False
    host = host_header.strip()
    if host.startswith("["):  # bracketed IPv6, e.g. [::1]:8321
        host = host[1 : host.find("]")]
    else:
        host = host.rsplit(":", 1)[0]
    if host.lower() == "localhost":
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


@app.middleware("http")
async def _reject_untrusted_requests(request, call_next):
    if not _is_trusted_host(request.headers.get("host", "")):
        return PlainTextResponse("Forbidden", status_code=403)
    if request.method == "POST":
        # Browsers send Origin on cross-origin POSTs; a mismatch means a
        # foreign web page is blind-POSTing at the dashboard (CSRF) — it
        # could otherwise delete searches or trigger scans.
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host", ""):
            return PlainTextResponse("Forbidden", status_code=403)
    return await call_next(request)


app.mount(
    "/static",
    StaticFiles(directory=BASE_DIR / "app" / "web" / "static"),
    name="static",
)
app.include_router(router)
