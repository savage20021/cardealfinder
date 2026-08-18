"""Per-source pacing: quiet hours, throttling, jitter, manual override."""

from datetime import datetime, timedelta, timezone

from app.services.source_policy import (
    in_quiet_hours,
    is_source_due,
    parse_quiet_hours,
    policy_for,
    schedule_next,
)


def _local(hour: int) -> datetime:
    """An aware local-time datetime at the given hour today."""
    return datetime.now().astimezone().replace(
        hour=hour, minute=0, second=0, microsecond=0
    )


# --- quiet hours ------------------------------------------------------- #

def test_parse_quiet_hours():
    assert parse_quiet_hours("22-7") == (22, 7)
    assert parse_quiet_hours(" 1 - 5 ") == (1, 5)
    assert parse_quiet_hours("") is None
    assert parse_quiet_hours(None) is None
    assert parse_quiet_hours("nonsense") is None
    assert parse_quiet_hours("9-9") is None       # zero-length window
    assert parse_quiet_hours("25-7") is None      # out of range


def test_quiet_window_wrapping_midnight():
    window = (22, 7)
    assert in_quiet_hours(_local(23), window)
    assert in_quiet_hours(_local(3), window)
    assert in_quiet_hours(_local(22), window)     # inclusive start
    assert not in_quiet_hours(_local(7), window)  # exclusive end
    assert not in_quiet_hours(_local(12), window)


def test_quiet_window_same_day():
    window = (1, 5)
    assert in_quiet_hours(_local(2), window)
    assert not in_quiet_hours(_local(6), window)
    assert not in_quiet_hours(_local(23), window)


def test_no_window_is_never_quiet():
    assert not in_quiet_hours(_local(3), None)


# --- policy ------------------------------------------------------------ #

def test_facebook_is_throttled_others_are_not():
    fb = policy_for("facebook")
    assert fb.min_interval_hours >= 1
    assert fb.quiet_hours is not None

    for name in ("carsguide", "autotrader"):
        assert policy_for(name).min_interval_hours == 0
        assert policy_for(name).quiet_hours is None


# --- due checks -------------------------------------------------------- #

def test_unthrottled_source_always_due():
    due, _ = is_source_due("carsguide", {})
    assert due


def test_first_run_is_due():
    # Midday so quiet hours don't interfere
    due, _ = is_source_due("facebook", {}, now=_local(12))
    assert due


def test_throttled_until_next_run_time():
    now = _local(12)
    future = (now + timedelta(hours=3)).isoformat()
    due, why = is_source_due("facebook", {"facebook": future}, now=now)
    assert not due
    assert "throttled" in why

    past = (now - timedelta(minutes=1)).isoformat()
    due, _ = is_source_due("facebook", {"facebook": past}, now=now)
    assert due


def test_quiet_hours_block_even_when_due():
    due, why = is_source_due("facebook", {}, now=_local(3))
    assert not due
    assert "quiet hours" in why


def test_manual_scan_bypasses_everything():
    now = _local(3)  # quiet hours AND throttled
    future = (now + timedelta(hours=3)).isoformat()
    due, _ = is_source_due(
        "facebook", {"facebook": future}, now=now, force=True
    )
    assert due


def test_corrupt_timestamp_does_not_block():
    due, _ = is_source_due(
        "facebook", {"facebook": "not-a-date"}, now=_local(12)
    )
    assert due


# --- scheduling -------------------------------------------------------- #

def test_schedule_next_sets_future_time_within_jitter():
    now = datetime.now(timezone.utc)
    state: dict[str, str] = {}
    schedule_next("facebook", state, now=now)

    nxt = datetime.fromisoformat(state["facebook"])
    delta_hours = (nxt - now).total_seconds() / 3600
    policy = policy_for("facebook")
    jitter_h = policy.jitter_minutes / 60
    assert delta_hours > 0
    assert (policy.min_interval_hours - jitter_h - 0.01
            <= delta_hours
            <= policy.min_interval_hours + jitter_h + 0.01)


def test_schedule_next_is_noop_for_unthrottled_source():
    state: dict[str, str] = {}
    schedule_next("carsguide", state)
    assert "carsguide" not in state


def test_jitter_produces_varying_times():
    """Runs must not be clockwork-regular — that's a bot signal."""
    now = datetime.now(timezone.utc)
    times = set()
    for _ in range(25):
        state: dict[str, str] = {}
        schedule_next("facebook", state, now=now)
        times.add(state["facebook"])
    assert len(times) > 1
