"""Web routes: dashboard pages + JSON/status endpoints."""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.config import BASE_DIR
from app.database import Repository, get_session
from app.models import SearchCriteria
from app.scheduler import get_next_run_time, reschedule
from app.scrapers import SCRAPER_CLASSES
from app.services import state as state_service
from app.services.scan import run_scan

logger = logging.getLogger(__name__)
router = APIRouter()
templates = Jinja2Templates(directory=BASE_DIR / "app" / "web" / "templates")


def _localdt(value):
    """DB datetimes are naive UTC — render them in the machine's timezone."""
    from datetime import timezone

    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone().strftime("%d %b %H:%M")


templates.env.filters["localdt"] = _localdt

_scan_task: asyncio.Task | None = None


def _scan_running() -> bool:
    return _scan_task is not None and not _scan_task.done()


# --------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------- #

@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    runtime = state_service.load_state()
    with get_session() as session:
        repo = Repository(session)
        searches = repo.list_searches()
        last = repo.last_scan()
        logs = repo.recent_scan_logs(10)
        matches = repo.recent_matches(12)
        counts = {s.id: repo.match_count(s.id) for s in searches}
    sources = [
        {
            "name": name,
            "display": cls.display_name,
            "enabled": runtime.source_enabled(name),
            "browser": cls.requires_browser,
            "default_off": not cls.enabled_by_default,
        }
        for name, cls in SCRAPER_CLASSES.items()
    ]
    return templates.TemplateResponse(request, "index.html", {
        "searches": searches,
        "counts": counts,
        "last_scan": last,
        "next_run": get_next_run_time(),
        "logs": logs,
        "matches": matches,
        "sources": sources,
        "runtime": runtime,
        "scan_running": _scan_running(),
    })


@router.get("/matches", response_class=HTMLResponse)
async def matches_page(request: Request, search_id: int | None = None):
    with get_session() as session:
        repo = Repository(session)
        matches = repo.recent_matches(200, search_id=search_id)
        searches = repo.list_searches()
    return templates.TemplateResponse(request, "matches.html", {
        "matches": matches,
        "searches": searches,
        "search_id": search_id,
    })


@router.get("/search/new", response_class=HTMLResponse)
async def new_search(request: Request):
    return templates.TemplateResponse(request, "search_form.html", {
        "criteria": SearchCriteria(name=""),
        "sources": list(SCRAPER_CLASSES),
        "is_new": True,
    })


@router.get("/search/{search_id}", response_class=HTMLResponse)
async def edit_search(request: Request, search_id: int):
    with get_session() as session:
        criteria = Repository(session).get_search(search_id)
    if criteria is None:
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(request, "search_form.html", {
        "criteria": criteria,
        "sources": list(SCRAPER_CLASSES),
        "is_new": False,
    })


# --------------------------------------------------------------------- #
# Actions
# --------------------------------------------------------------------- #

@router.post("/search/save")
async def save_search(request: Request):
    form = await request.form()
    search_id = form.get("search_id") or ""
    criteria = SearchCriteria(
        id=int(search_id) if search_id else None,
        name=form.get("name") or "My search",
        enabled=form.get("enabled") is not None,
        make=form.get("make"),
        model=form.get("model"),
        variant=form.get("variant"),
        year_min=int(form["year_min"]) if form.get("year_min") else None,
        year_max=int(form["year_max"]) if form.get("year_max") else None,
        transmission=form.get("transmission") or None,
        fuel_type=form.get("fuel_type") or None,
        drive_type=form.get("drive_type"),
        colour=form.get("colour"),
        price_min=int(form["price_min"]) if form.get("price_min") else None,
        price_max=int(form["price_max"]) if form.get("price_max") else None,
        odometer_max=int(form["odometer_max"])
        if form.get("odometer_max") else None,
        postcode=form.get("postcode"),
        radius_km=int(form["radius_km"]) if form.get("radius_km") else None,
        states=form.get("states", ""),
        seller_filter=form.get("seller_filter", "both"),
        include_keywords=form.get("include_keywords", ""),
        exclude_keywords=form.get("exclude_keywords", ""),
        condition_keywords=form.get("condition_keywords", ""),
        sources=form.getlist("sources"),
        recipients=form.get("recipients", ""),
    )
    with get_session() as session:
        Repository(session).save_search(criteria)
    return RedirectResponse("/", status_code=303)


@router.post("/search/{search_id}/delete")
async def delete_search(search_id: int):
    with get_session() as session:
        Repository(session).delete_search(search_id)
    return RedirectResponse("/", status_code=303)


@router.post("/search/{search_id}/toggle")
async def toggle_search(search_id: int):
    with get_session() as session:
        repo = Repository(session)
        criteria = repo.get_search(search_id)
        if criteria is not None:
            criteria.enabled = not criteria.enabled
            repo.save_search(criteria)
    return RedirectResponse("/", status_code=303)


@router.post("/scan/run")
async def run_scan_now():
    global _scan_task
    if not _scan_running():
        _scan_task = asyncio.create_task(run_scan(trigger="manual"))
    return RedirectResponse("/", status_code=303)


@router.post("/settings/source/{name}/toggle")
async def toggle_source(name: str):
    runtime = state_service.load_state()
    runtime.enabled_sources[name] = not runtime.source_enabled(name)
    state_service.save_state(runtime)
    return RedirectResponse("/", status_code=303)


@router.post("/settings/interval")
async def set_interval(hours: float = Form(...)):
    runtime = state_service.load_state()
    runtime.scan_interval_hours = hours
    state_service.save_state(runtime)
    reschedule()
    return RedirectResponse("/", status_code=303)


@router.post("/settings/channel/{channel}/toggle")
async def toggle_channel(channel: str):
    runtime = state_service.load_state()
    if channel == "email":
        runtime.email_enabled = not runtime.email_on()
    elif channel == "telegram":
        runtime.telegram_enabled = not runtime.telegram_on()
    state_service.save_state(runtime)
    return RedirectResponse("/", status_code=303)


@router.post("/match/{match_id}/favourite")
async def favourite_match(match_id: int, value: bool = Form(True)):
    with get_session() as session:
        Repository(session).set_favourite(match_id, value)
    return RedirectResponse("/matches", status_code=303)


# --------------------------------------------------------------------- #
# JSON status (polled by the dashboard while a scan runs)
# --------------------------------------------------------------------- #

@router.get("/api/status")
async def status():
    with get_session() as session:
        repo = Repository(session)
        last = repo.last_scan()
    return JSONResponse({
        "scan_running": _scan_running(),
        "last_scan": {
            "started_at": last.started_at.isoformat() if last else None,
            "status": last.status if last else None,
            "listings_found": last.listings_found if last else 0,
            "new_matches": last.new_matches if last else 0,
        } if last else None,
        "next_run": (
            get_next_run_time().isoformat() if get_next_run_time() else None
        ),
    })
