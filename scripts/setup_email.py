"""Interactive email (SMTP) setup for Car Deal Finder.

What this does:
  1. Works out your provider's SMTP server from your address
  2. Asks for your password WITHOUT echoing it, and never stores it
     anywhere except your local .env
  3. Actually sends a test email before saving anything, so you find out
     immediately if the credentials are wrong
  4. Sends a real sample alert so you can see the format
  5. Writes EMAIL_* settings into .env, leaving everything else alone

IMPORTANT for Gmail (and most providers): your normal account password
will NOT work. You need an App Password:
    https://myaccount.google.com/apppasswords
That requires 2-Step Verification to be on. The App Password is 16
letters; spaces in it don't matter.

Usage:
    python scripts/setup_email.py
"""

from __future__ import annotations

import asyncio
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import aiosmtplib  # noqa: E402
from email.message import EmailMessage  # noqa: E402

from _env_file import read_env_value, upsert_env  # noqa: E402
from app.config import BASE_DIR  # noqa: E402

ENV_PATH = BASE_DIR / ".env"

# domain -> (smtp host, port). 587 = STARTTLS, 465 = implicit TLS.
PROVIDERS = {
    "gmail.com": ("smtp.gmail.com", 587),
    "googlemail.com": ("smtp.gmail.com", 587),
    "outlook.com": ("smtp-mail.outlook.com", 587),
    "hotmail.com": ("smtp-mail.outlook.com", 587),
    "live.com": ("smtp-mail.outlook.com", 587),
    "yahoo.com": ("smtp.mail.yahoo.com", 587),
    "yahoo.com.au": ("smtp.mail.yahoo.com", 587),
    "icloud.com": ("smtp.mail.me.com", 587),
    "me.com": ("smtp.mail.me.com", 587),
    "bigpond.com": ("smtp.telstra.com", 587),
    "optusnet.com.au": ("mail.optusnet.com.au", 587),
}

APP_PASSWORD_HELP = {
    "smtp.gmail.com": "https://myaccount.google.com/apppasswords",
    "smtp.mail.me.com": "https://appleid.apple.com (Sign-In and Security)",
    "smtp.mail.yahoo.com": "https://login.yahoo.com/account/security",
}


def ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        answer = input(f"{prompt}{suffix}: ").strip()
    except EOFError:
        print("\nThis script needs an interactive terminal. Run it directly:")
        print("  python scripts/setup_email.py")
        raise SystemExit(1)
    return answer or default


async def send_test_email(
    host: str, port: int, username: str, password: str,
    sender: str, recipients: list[str],
) -> None:
    """Raises on failure — we only save settings once this succeeds."""
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = sender
    msg["Subject"] = "✅ Car Deal Finder connected"
    msg.set_content(
        "Car Deal Finder can now email you.\n\n"
        "You'll get a message whenever a car matches one of your searches, "
        "ranked best deal first.\n"
    )
    await aiosmtplib.send(
        msg,
        sender=sender,
        recipients=recipients,
        hostname=host,
        port=port,
        username=username,
        password=password,
        start_tls=port == 587,
        use_tls=port == 465,
        timeout=30,
    )


async def send_sample_alert() -> bool:
    """Send a genuine alert built from the best match already in the
    database, so the format can be checked before trusting it."""
    from app.config import get_settings
    from app.database import Repository, get_session
    from app.models import Listing
    from app.notifications.base import MatchNotification
    from app.notifications.email import EmailNotifier

    get_settings.cache_clear()  # pick up what we just wrote to .env
    with get_session() as session:
        matches = Repository(session).recent_matches(50)
        if not matches:
            return False
        best = max(matches, key=lambda m: m.deal_score or 0)
        notification = MatchNotification(
            match_id=best.id,
            listing=Listing(**best.listing.data),
            search_name=f"{best.search.name} (sample)",
            match_type=best.match_type,
            deal_score=best.deal_score,
            reasons=list(best.reasons or [])[:6],
        )
    await EmailNotifier().send([notification])
    return True


def explain_auth_failure(host: str, username: str) -> None:
    print("\n✗ The mail server rejected those credentials.")
    help_url = APP_PASSWORD_HELP.get(host)
    if help_url:
        print("\n  Almost always this means you used your normal account")
        print("  password. Most providers require an APP PASSWORD for")
        print("  programs like this:")
        print(f"      {help_url}")
        if host == "smtp.gmail.com":
            print("\n  For Gmail you must have 2-Step Verification turned on")
            print("  first, otherwise the App Passwords page won't appear.")
            print("  The password is 16 letters — spaces don't matter.")
    else:
        print(f"  Check the password for {username}, and whether your")
        print("  provider needs an app-specific password.")
    print("\n  Nothing was saved. Run this again once you have it.")


async def main() -> int:
    print("\nCar Deal Finder — email setup\n" + "=" * 46)

    sender = ask(
        "\nYour email address (the one that will SEND the alerts)",
        read_env_value(ENV_PATH, "SMTP_USERNAME"),
    )
    if not sender or "@" not in sender:
        print("That doesn't look like an email address.")
        return 1

    domain = sender.split("@")[-1].lower()
    host, port = PROVIDERS.get(domain, ("", 587))
    if host:
        print(f"  Using {host}:{port} for {domain}")
    else:
        host = ask("SMTP server for your provider", "")
        if not host:
            print("Need an SMTP server to continue.")
            return 1
        port = int(ask("SMTP port", "587") or 587)

    if host in APP_PASSWORD_HELP:
        print(f"\n  NOTE: {domain} needs an App Password, not your normal")
        print(f"  password. Create one here: {APP_PASSWORD_HELP[host]}")

    try:
        password = getpass.getpass("\nPassword (hidden as you type): ").strip()
    except (EOFError, Exception) as exc:  # noqa: BLE001
        print(f"\nCould not read the password securely ({exc}).")
        print("Run this in a normal terminal window.")
        return 1
    # Providers display app passwords in groups of four; spaces aren't part
    # of the secret.
    password = password.replace(" ", "")
    if not password:
        print("No password given — nothing to do.")
        return 1

    default_to = read_env_value(ENV_PATH, "EMAIL_TO") or sender
    if default_to == "you@gmail.com":  # leftover from .env.example
        default_to = sender
    recipients_raw = ask(
        "\nWho should get the alerts? (comma-separated, you can add mates)",
        default_to,
    )
    recipients = [r.strip() for r in recipients_raw.split(",") if r.strip()]
    if not recipients:
        print("Need at least one recipient.")
        return 1

    print(f"\nSending a test email to {len(recipients)} recipient(s)...")
    try:
        await send_test_email(
            host, port, sender, password, sender, recipients
        )
    except aiosmtplib.SMTPAuthenticationError:
        explain_auth_failure(host, sender)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"\n✗ Could not send: {exc}")
        print("  Nothing was saved. Check the server/port and try again.")
        return 1
    print("✓ Test email sent — check your inbox")

    upsert_env(ENV_PATH, {
        "EMAIL_ENABLED": "true",
        "SMTP_HOST": host,
        "SMTP_PORT": str(port),
        "SMTP_USERNAME": sender,
        "SMTP_PASSWORD": password,
        "EMAIL_FROM": sender,
        "EMAIL_TO": ", ".join(recipients),
    })
    print(f"✓ Saved to {ENV_PATH}")

    try:
        if await send_sample_alert():
            print("✓ Sample car alert sent so you can see the format")
    except Exception as exc:  # noqa: BLE001
        print(f"  (Skipped sample alert: {exc})")

    print("\n" + "=" * 46)
    print("Done. Restart the app so it picks up the new settings:")
    print("  Stop-ScheduledTask -TaskName CarDealFinder; "
          "Start-ScheduledTask -TaskName CarDealFinder")
    print("\nRecipients are always BCC'd, so nobody sees anyone else's")
    print("address. Per-search recipients can be set in the dashboard.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
