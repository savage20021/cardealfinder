"""The setup scripts edit the user's real .env — make sure the writer only
ever touches the keys it's given, and never mangles anything else."""

import importlib

import pytest

env_file = importlib.import_module("scripts._env_file")

EXISTING = """\
# Car Deal Finder configuration
DEBUG=false
LOG_LEVEL=INFO

# --- Email notifications ---
EMAIL_ENABLED=false
SMTP_PASSWORD=super-secret
EMAIL_TO=me@example.com

# --- Telegram notifications ---
TELEGRAM_ENABLED=false
TELEGRAM_BOT_TOKEN=
"""


@pytest.fixture
def env_path(tmp_path):
    path = tmp_path / ".env"
    path.write_text(EXISTING, encoding="utf-8")
    return path


def test_updates_existing_keys_in_place(env_path):
    env_file.upsert_env(env_path, {
        "EMAIL_ENABLED": "true",
        "SMTP_PASSWORD": "new-app-password",
    })
    text = env_path.read_text(encoding="utf-8")
    assert "EMAIL_ENABLED=true" in text
    assert "SMTP_PASSWORD=new-app-password" in text
    assert "super-secret" not in text
    assert text.count("EMAIL_ENABLED=") == 1
    assert text.count("SMTP_PASSWORD=") == 1


def test_preserves_unrelated_settings_and_comments(env_path):
    env_file.upsert_env(env_path, {"EMAIL_TO": "a@b.com"})
    text = env_path.read_text(encoding="utf-8")
    assert "SMTP_PASSWORD=super-secret" in text
    assert "TELEGRAM_ENABLED=false" in text
    assert "# --- Email notifications ---" in text
    assert "DEBUG=false" in text


def test_appends_missing_keys(tmp_path):
    path = tmp_path / ".env"
    path.write_text("DEBUG=false\n", encoding="utf-8")
    env_file.upsert_env(path, {"EMAIL_TO": "a@b.com"})
    text = path.read_text(encoding="utf-8")
    assert "DEBUG=false" in text
    assert "EMAIL_TO=a@b.com" in text


def test_creates_file_when_missing(tmp_path):
    path = tmp_path / "nested" / ".env"
    env_file.upsert_env(path, {"EMAIL_ENABLED": "true"})
    assert path.read_text(encoding="utf-8").strip() == "EMAIL_ENABLED=true"


def test_does_not_match_similarly_named_keys(tmp_path):
    path = tmp_path / ".env"
    path.write_text(
        "EMAIL_TO_BACKUP=old@b.com\nEMAIL_TO=first@b.com\n", encoding="utf-8"
    )
    env_file.upsert_env(path, {"EMAIL_TO": "new@b.com"})
    text = path.read_text(encoding="utf-8")
    assert "EMAIL_TO_BACKUP=old@b.com" in text
    assert "EMAIL_TO=new@b.com" in text


def test_read_env_value(env_path):
    assert env_file.read_env_value(env_path, "EMAIL_TO") == "me@example.com"
    assert env_file.read_env_value(env_path, "TELEGRAM_BOT_TOKEN") == ""
    assert env_file.read_env_value(env_path, "NOT_PRESENT") == ""


def test_read_env_value_missing_file(tmp_path):
    assert env_file.read_env_value(tmp_path / "nope.env", "EMAIL_TO") == ""


@pytest.mark.parametrize("secret", [
    "plain16charspass",
    "p@ss=w0rd$pecials",
    "has#hash#inside",       # '#' would otherwise read as a comment
    'quote"inside',
    "trailing space ",
])
def test_passwords_round_trip(env_path, secret):
    env_file.upsert_env(env_path, {"SMTP_PASSWORD": secret})
    assert env_file.read_env_value(env_path, "SMTP_PASSWORD") == secret


def test_hash_containing_value_is_quoted_for_dotenv(env_path):
    """python-dotenv treats an unquoted '#' as a comment, which would
    silently truncate the password."""
    env_file.upsert_env(env_path, {"SMTP_PASSWORD": "abc#def"})
    line = [
        l for l in env_path.read_text(encoding="utf-8").splitlines()
        if l.startswith("SMTP_PASSWORD=")
    ][0]
    assert line == 'SMTP_PASSWORD="abc#def"'


def test_dotenv_actually_parses_what_we_write(tmp_path):
    """End-to-end: what we write must survive the real parser the app uses."""
    from dotenv import dotenv_values

    path = tmp_path / ".env"
    secrets = {
        "SMTP_PASSWORD": "abc#def",
        "EMAIL_TO": "me@example.com, mate@example.com",
        "TELEGRAM_BOT_TOKEN": "123456:AAE-xyz_ABC",
    }
    env_file.upsert_env(path, secrets)
    parsed = dotenv_values(path)
    for key, expected in secrets.items():
        assert parsed[key] == expected
