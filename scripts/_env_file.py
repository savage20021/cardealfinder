"""Shared .env editing for the setup scripts.

Kept deliberately conservative: it rewrites only the keys it's given and
leaves every other line — including comments and blank lines — exactly as
it found them. Guarded by tests/test_env_file.py.
"""

from __future__ import annotations

import re
from pathlib import Path


def _quote(value: str) -> str:
    """Quote values the dotenv parser would otherwise misread — notably a
    '#' (taken as a comment) or leading/trailing spaces. Matters for
    passwords, which can contain anything."""
    if value and (
        value.strip() != value
        or "#" in value
        or '"' in value
        or "'" in value
    ):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        inner = value[1:-1]
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    return value


def upsert_env(env_path: Path, values: dict[str, str]) -> None:
    """Set keys in a .env file, preserving all other content."""
    lines = (
        env_path.read_text(encoding="utf-8").splitlines()
        if env_path.exists() else []
    )
    for key, raw in values.items():
        value = _quote(raw)
        # Anchored and escaped so TELEGRAM_CHAT_ID never matches
        # TELEGRAM_CHAT_ID_BACKUP.
        pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
        for i, line in enumerate(lines):
            if pattern.match(line):
                lines[i] = f"{key}={value}"
                break
        else:
            lines.append(f"{key}={value}")
    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def read_env_value(env_path: Path, key: str) -> str:
    """Current value of a key, or '' if unset. Used to prefill prompts."""
    if not env_path.exists():
        return ""
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=(.*)$")
    for line in env_path.read_text(encoding="utf-8").splitlines():
        match = pattern.match(line)
        if match:
            return _unquote(match.group(1))
    return ""
