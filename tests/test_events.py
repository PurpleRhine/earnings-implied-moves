"""[A1]-[A4]: which filing is the earnings release, when it was public, and the trade window."""

import datetime as dt

import pandas as pd
import pytest

from earnings_strangle.events import classify_timing, earnings_releases, event_table, trade_window

TZ = "America/New_York"


def ts(text: str) -> pd.Timestamp:
    return pd.Timestamp(text, tz="UTC")


@pytest.mark.parametrize("utc, expected", [
    ("2025-01-29 21:09", "after_close"),   # Tesla Q4 2024: 16:09 EST
    ("2024-07-23 20:10", "after_close"),   # 16:10 EDT - would be 15:10 without daylight saving time
    ("2024-11-05 12:00", "before_open"),   # 07:00 EST
    ("2024-07-01 13:45", "intraday"),      # 09:45 EDT
    ("2024-07-01 13:25", "before_open"),   # 09:25 EDT
    ("2024-12-02 21:00", "after_close"),   # exactly 16:00 EST counts as after the close
])
def test_classify_timing_handles_daylight_saving(utc, expected):
    assert classify_timing(ts(utc), TZ, "09:30", "16:00") == expected


SESSIONS = [dt.date(2025, 1, d) for d in (27, 28, 29, 30, 31)] + [dt.date(2025, 2, 3)]


@pytest.mark.parametrize("utc, timing, expected", [
    ("2025-01-29 21:09", "after_close", (dt.date(2025, 1, 29), dt.date(2025, 1, 30))),
    ("2025-02-03 12:00", "before_open", (dt.date(2025, 1, 31), dt.date(2025, 2, 3))),   # Monday morning
    ("2025-01-31 21:30", "after_close", (dt.date(2025, 1, 31), dt.date(2025, 2, 3))),   # Friday evening
    ("2025-02-01 15:00", "after_close", (dt.date(2025, 1, 31), dt.date(2025, 2, 3))),   # Saturday
    ("2025-01-29 16:00", "intraday", (None, None)),
    ("2025-02-03 21:30", "after_close", (None, None)),                                  # no later session
])
def test_trade_window(utc, timing, expected):
    assert trade_window(ts(utc), timing, SESSIONS, TZ) == expected


def _filings() -> pd.DataFrame:
    rows = [
        ("8-K", "2025-01-02 13:05", "2.02,9.01"),   # deliveries, also filed under Item 2.02
        ("8-K", "2025-01-15 21:00", "5.02"),        # unrelated 8-K
        ("8-K", "2025-01-29 21:09", "2.02,9.01"),   # the earnings release
        ("10-K", "2025-01-30 01:00", ""),
        ("8-K", "2025-04-02 13:05", "2.02"),        # deliveries, no periodic report within 45 days after it
        ("10-Q", "2025-07-24 20:30", ""),           # no 2.02 8-K in the 45 days before -> no event
    ]
    frame = pd.DataFrame(rows, columns=["form", "accepted", "items"])
    frame["accepted_utc"] = pd.to_datetime(frame["accepted"], utc=True)
    frame["filing_date"] = frame["accepted_utc"].dt.date
    return frame.drop(columns="accepted")


def test_earnings_release_is_last_item_202_before_the_periodic_report():
    releases = earnings_releases(_filings(), 45)
    assert len(releases) == 1
    assert releases.loc[0, "accepted_utc"] == ts("2025-01-29 21:09")
    assert releases.loc[0, "periodic_form"] == "10-K"


def test_event_table_excludes_intraday_releases(config):
    releases = pd.DataFrame({"accepted_utc": [ts("2025-01-29 21:09"), ts("2025-01-28 15:00")],
                             "periodic_form": ["10-K", "10-Q"]})
    table = event_table(releases, "TSLA", "tesla", SESSIONS, config, "2025-01-01", None)
    assert list(table["status"]) == ["ok", "excluded: released during the session [A3]"]
    assert table.loc[0, "accepted_local"] == "2025-01-29 16:09"
    assert table.loc[0, "exit_session"] == dt.date(2025, 1, 30)
