"""Convenience launcher: python run.py

Also the entry point used by the auto-start scheduled task, which runs it
under pythonw.exe with no console attached — see _ensure_std_streams().
"""

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _ensure_std_streams() -> None:
    """Guarantee sys.stdout/stderr are writable.

    Under the scheduled task the app runs via pythonw.exe with no console,
    so the standard streams are either None or bound to invalid handles.
    Anything that writes to them — including uvicorn's own logger — then
    blows up during startup. Point the broken ones at a file instead.
    """
    fallback = None
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        usable = stream is not None
        if usable:
            try:
                stream.write("")
                stream.flush()
            except Exception:
                usable = False
        if not usable:
            if fallback is None:
                (BASE_DIR / "data").mkdir(parents=True, exist_ok=True)
                fallback = open(
                    BASE_DIR / "data" / "startup.log",
                    "a", encoding="utf-8", buffering=1,
                )
            setattr(sys, name, fallback)


_ensure_std_streams()

import uvicorn  # noqa: E402

from app.config import get_settings  # noqa: E402

if __name__ == "__main__":
    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
    )
