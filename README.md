# 🚗 Car Deal Finder

Automatically scans Australian car listing websites on a schedule, matches
listings against your saved searches, scores every match from 0–10, and
notifies you by **email** and/or **Telegram** the moment something good
appears — including **price drops** on cars you've already seen.

Runs entirely on your own machine (or a $5 VPS / Docker host). SQLite
storage, no accounts, no cloud.

---

## Features

- **Multi-site scraping** with one adapter per website:
  Gumtree, CarsGuide, Cars Galore enabled out of the box; Carsales,
  AutoTrader and Facebook Marketplace included but off by default (see
  [Legal & site terms](#legal--site-terms)). A demo scraper with fake data
  lets you test the whole pipeline safely.
- **Saved searches**: make/model/variant (fuzzy matched), year range,
  price range, max km, transmission, fuel, drive type, colour, state,
  postcode + radius, private/dealer filter, include/exclude keywords.
- **Duplicate detection**: a listing is only notified once. Re-notifies
  only on real price drops (≥ 3% by default) or significant description
  changes. Full price history is stored per listing.
- **Search edits apply immediately**: anything you change in the dashboard
  takes effect on the next scan — no restart. Widening a filter also
  *backfills*, re-testing cars already in the database against the new
  criteria and flagging them `NOW MATCHES` rather than pretending they
  were just listed. Only `.env` changes (SMTP credentials, Facebook
  pacing) need a restart.
- **Deal score (0–10)**: ranks matches by price vs. market estimate
  (median of comparable listings seen), km-for-age, listing freshness,
  condition signals (one owner, FSH, no accidents…), and red flags
  (write-off, hail, not running). Notifications arrive best-deal-first
  with the reasons spelled out.
- **Scheduler**: hourly / 6h / 12h / daily, or a cron expression
  (`SCAN_CRON=0 7,19 * * *`). Change the interval live from the dashboard.
- **Per-source pacing**: Facebook is the only source tied to a login, so it
  runs on its own slower, jittered schedule (default every ~4h, ±60 min)
  and sleeps overnight (22:00–07:00), while the other sites keep to the
  main interval. Skips are shown in the scan log with the reason.
  "Run scan now" bypasses both.
- **Web dashboard** at `http://localhost:8321`: searches CRUD, run-now
  button, match history with scores, per-site toggles, notification
  toggles, scan logs with per-site stats and errors.
- **Reliability**: retries with backoff, per-request random delays,
  robots.txt respected, user-agent rotation, timeouts, one broken site
  never kills a scan.

## Quick start

```bash
cd cardealfinder
python -m venv .venv
.venv\Scripts\activate          # Windows   (source .venv/bin/activate on Linux/Mac)
pip install -r requirements.txt
playwright install chromium      # only needed for browser-based scrapers

copy .env.example .env           # then edit .env (notifications etc.)
python run.py
```

Open <http://localhost:8321>, click **+ Add search**, then **Run scan
now**. Leave the *Demo* website enabled on your first scan to see the whole
pipeline work end-to-end with fake data, then turn it off.

Optional — enable postcode radius post-filtering:

```bash
python scripts/download_postcodes.py
```

(Without it, each website's own location search still applies.)

### Run it automatically (Windows)

To have the app start itself whenever you're logged in — and simply not run
while the PC is off:

```bash
powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1
```

That registers a Task Scheduler job under your own account (no admin
needed) that launches the app at log on via `pythonw.exe`, so there's no
console window. When Windows shuts down the process goes with it; next
time you log in it starts again. Scans resume on the normal schedule, and
APScheduler coalesces anything missed while the machine was off.

- Start/stop now: `Start-ScheduledTask -TaskName CarDealFinder` /
  `Stop-ScheduledTask -TaskName CarDealFinder`
- Logs: `data\cardealfinder.log` (rotating, 2 MB × 3)
- Remove: `powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1 -Uninstall`

Because there's no console in this mode, `run.py` redirects unusable
standard streams to `data\startup.log` — without that, uvicorn's logger
crashes on startup under Task Scheduler.

### Docker

```bash
docker compose up -d --build
```

The dashboard is on port 8321; the SQLite DB, runtime state and postcode
data persist in `./data`.

## Notifications

**Email** — run:

```bash
python scripts/setup_email.py
```

It picks the SMTP server from your address, asks for your password without
echoing it, **sends a test email before saving anything** so a wrong
password fails immediately, then writes the `EMAIL_*` settings to `.env`
and sends a real sample alert. Restart the app afterwards.

Gmail (and most providers) will reject your normal account password — you
need an [App Password](https://myaccount.google.com/apppasswords), which
requires 2-Step Verification to be switched on first. The script detects
that failure and tells you exactly this.

(By hand instead: set `EMAIL_ENABLED=true`, `SMTP_HOST`, `SMTP_PORT`,
`SMTP_USERNAME`, `SMTP_PASSWORD`, `EMAIL_FROM`, `EMAIL_TO`.)

Recipients are always **BCC'd** (envelope-only — no `To`/`Cc`/`Bcc` header
carries them), so people on the list never see each other's addresses.

Each search can also name **its own recipients** in the search form. Leave
it blank to use `EMAIL_TO`, or set it to send a mate only the searches they
actually care about — one email goes out per distinct recipient list, so
your Hilux watcher doesn't get spammed with someone else's Corolla hunt.
(Telegram alerts always go to your own chat.)

**Telegram** — the quickest channel to set up, and the best one for your
phone. In Telegram, message [@BotFather](https://t.me/BotFather), send
`/newbot`, and copy the token it gives you. Then run:

```bash
python scripts/setup_telegram.py
```

It validates the token, waits for you to message your new bot, works out
your chat id automatically, writes all three `TELEGRAM_*` settings into
`.env`, and sends a test message plus a real sample alert. Restart the app
afterwards so it picks up the new settings.

(Doing it by hand instead: set `TELEGRAM_BOT_TOKEN`, find your chat id at
`https://api.telegram.org/bot<TOKEN>/getUpdates`, set `TELEGRAM_CHAT_ID`
and `TELEGRAM_ENABLED=true`.)

Channels are independent — enable either, both, or none (matches are still
recorded and visible on the dashboard).

## Project layout

```
app/
  config.py          # pydantic-settings; all env vars documented in .env.example
  main.py            # FastAPI app + lifespan (DB init, scheduler)
  models/            # Listing (normalized), SearchCriteria — pure Pydantic
  database/          # SQLAlchemy ORM, session mgmt, Repository (dedup lives here)
  scrapers/          # BaseScraper + one adapter per website + registry
  services/          # matching engine, deal scoring, scan orchestration, geo
  notifications/     # Notifier interface, email, telegram
  scheduler/         # APScheduler jobs
  web/               # routes, Jinja templates, CSS
scripts/             # postcode dataset downloader
tests/               # pytest suite (fully offline)
```

## Adding a website

1. Create `app/scrapers/mysite.py` with a `BaseScraper` subclass:

```python
class MySiteScraper(BaseScraper):
    name = "mysite"
    display_name = "My Site"
    base_url = "https://www.mysite.com.au"

    async def search(self, criteria: SearchCriteria) -> list[Listing]:
        resp = await self.fetch(self.build_url(criteria))  # rate-limited, retried
        ...parse...
        return [Listing(source=self.name, source_listing_id=..., ...)]
```

2. Register it in `SCRAPER_CLASSES` in `app/scrapers/__init__.py`.

That's it — the dashboard toggle, scan loop and notifications pick it up
automatically. Use `self.fetch()` for plain HTTP or `self.new_page()` for
a Playwright page (set `requires_browser = True`).

## Adding a notification channel

Subclass `Notifier` in `app/notifications/`, implement
`async send(notifications)`, and wire it into `build_notifiers()`. The
`MatchNotification` object gives you the listing, deal score, market value
and match reasons.

## Supported sites (verified Aug 2026)

| Site | How it's fetched | Notes |
|------|------------------|-------|
| **CarsGuide** | Plain HTTP (browser fallback) | ~78 listings/scan. The workhorse. |
| **AutoTrader** | Headless browser | ~26 listings/scan. Plain HTTP is 403; same platform as CarsGuide. |
| **Facebook Marketplace** | Persistent logged-in browser | Needs a one-time login — see below. Best source for private sellers. |

**Removed:** Gumtree and Carsales both block automated access outright
(Cloudflare-class blocking and a DataDome CAPTCHA respectively), and
carsgalore.com.au no longer resolves. Their adapters were deleted rather
than left permanently returning zero — git history has them if a site
ever reopens.

### Facebook Marketplace login

Logged-out Marketplace ignores your search and shows a generic feed, so the
scraper needs a real session:

```bash
python scripts/facebook_login.py
```

A visible Chrome window opens. Log in normally (including 2FA), then press
Enter in the terminal. Your session is saved to
`data/browser_profiles/facebook/` (stays on your machine) and every later
scan reuses it. To sign out, delete that folder.

> Automated collection is against Facebook's Terms of Service — you do this
> on your own account at your own risk. Keep scan intervals gentle.

Marketplace search isn't category-scoped, so a query like "toyota camry"
also returns parts and accessories. The adapter drops anything under
$1,000, drops cheap listings whose titles read like components (rims,
alternator, CarPlay unit…), and otherwise keeps listings whose title
starts with a year — how Facebook renders vehicles — or that cost over
$5,000. The component words are deliberately ignored above $3,000, since a
real car advertises "Apple CarPlay" or "new tyres" as features. It logs
how many it discarded rather than dropping them silently. Setting a
sensible minimum price on your searches helps too.

### Anti-bot handling

Browser-based adapters launch your real Chrome (falling back to bundled
Chromium) with automation fingerprints removed, an Australian locale/
timezone, and human-like scrolling. This app does **not** solve CAPTCHAs —
sites behind a hard challenge (DataDome and similar) are simply not
supported. If a site starts failing, set `HEADLESS_BROWSER=false` so a
visible window can clear softer challenges.

## Legal & site terms

- The scraper framework fetches politely: it respects `robots.txt` by
  default (`RESPECT_ROBOTS_TXT`), randomizes delays between requests
  (2–6 s), retries gently and never hammers a site.
- **Carsales / AutoTrader** use aggressive bot protection and their terms
  restrict automated access — the adapters are included but **disabled by
  default**. Enable them only if you've satisfied yourself it's OK for
  your use.
- **Facebook Marketplace**'s terms prohibit automated collection, and it
  usually requires login; the adapter is best-effort on the logged-out
  view and **disabled by default**. Enabling it is at your own
  account/IP risk.
- Scan intervals of 6–24 h with the default delays keep traffic to a few
  polite page loads per site per day.

## Tests

```bash
pytest
```

25 tests cover the matching engine, deal scoring, duplicate/price-drop
detection, and an end-to-end scan through the demo scraper. Tests never
touch the network or your real database.

## Roadmap hooks (already designed for)

- **AI deal scoring** — `score_listing()` is a pure function; swap in a
  Claude API call for market-value estimation behind the same interface.
- **PostgreSQL** — change `DATABASE_URL`; no code changes.
- **More channels** — Discord/SMS follow the `Notifier` interface.
- **Multiple users / cloud** — repository layer isolates all DB access.
