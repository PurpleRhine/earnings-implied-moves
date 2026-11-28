"""Earnings events: which 8-K is the earnings release, when it became public, and the trade window.

[A1] Companies use 8-K Item 2.02 ("Results of Operations") not only for quarterly results but also for
     production or delivery figures and preliminary numbers (Tesla files deliveries under 2.02 early in each
     quarter). The earnings release is taken as the *last* Item 2.02 filing within
     ``max_days_before_periodic_report`` days before a 10-Q or 10-K.
[A2] The EDGAR acceptance time is used as the announcement time. Press releases usually go out a few minutes
     earlier; the classification below only needs to know whether the news came before the open, during the
     session or after the close.
[A3] Before 09:30 New York time = before open, at or after 16:00 = after close. Releases during the session are
     excluded: no clean "before" price exists for them.
[A4] Entry: the last regular session that ends before the announcement. Exit: the first regular session after it.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd

PERIODIC_FORMS = ("10-Q", "10-K")


def earnings_releases(filings: pd.DataFrame, max_days_before_report: int) -> pd.DataFrame:
    """Pick one earnings 8-K per periodic report [A1]."""
    eight_k = filings[(filings["form"] == "8-K") & filings["items"].fillna("").str.split(",").apply(
        lambda items: "2.02" in [i.strip() for i in items])].sort_values("accepted_utc")
    reports = filings[filings["form"].isin(PERIODIC_FORMS)].sort_values("accepted_utc")
    rows = []
    for _, report in reports.iterrows():
        window_start = report["accepted_utc"] - pd.Timedelta(days=max_days_before_report)
        candidates = eight_k[(eight_k["accepted_utc"] <= report["accepted_utc"] + pd.Timedelta(hours=12))
                             & (eight_k["accepted_utc"] >= window_start)]
        if candidates.empty:
            continue
        release = candidates.iloc[-1]
        rows.append({"accepted_utc": release["accepted_utc"], "filing_date": release["filing_date"],
                     "items": release["items"], "periodic_form": report["form"],
                     "periodic_filing_date": report["filing_date"]})
    releases = pd.DataFrame(rows, columns=["accepted_utc", "filing_date", "items", "periodic_form",
                                           "periodic_filing_date"])
    return releases.drop_duplicates("accepted_utc").reset_index(drop=True)


def classify_timing(accepted_utc: pd.Timestamp, tz: str, market_open: str, market_close: str) -> str:
    """before_open | intraday | after_close, in exchange time [A3]."""
    local = accepted_utc.tz_convert(tz)
    clock = local.strftime("%H:%M")
    if clock < market_open:
        return "before_open"
    if clock >= market_close:
        return "after_close"
    return "intraday"


def trade_window(accepted_utc: pd.Timestamp, timing: str, trading_days: list[dt.date],
                 tz: str) -> tuple[dt.date | None, dt.date | None]:
    """(entry session, exit session) around the announcement [A4]; (None, None) if not determinable.

    ``trading_days`` are the regular sessions of the stock, taken from its daily bars (no holiday calendar
    needed). After the close: entry = the announcement day if it is a session, otherwise the last session before;
    exit = the next session. Before the open: entry = the last session before the announcement day; exit = the
    announcement day or the next session after it.
    """
    day = accepted_utc.tz_convert(tz).date()
    sessions = sorted(trading_days)
    if timing == "after_close":
        before = [d for d in sessions if d <= day]
        after = [d for d in sessions if d > day]
    elif timing == "before_open":
        before = [d for d in sessions if d < day]
        after = [d for d in sessions if d >= day]
    else:
        return None, None
    if not before or not after:
        return None, None
    return before[-1], after[0]


def event_table(releases: pd.DataFrame, ticker: str, group: str, trading_days: list[dt.date], config: dict,
                start: str, end: str | None) -> pd.DataFrame:
    """One row per earnings release with timing class, entry and exit session and a status."""
    tz = config["trade"]["timezone"]
    ev = config["events"]
    rows = []
    for _, release in releases.iterrows():
        timing = classify_timing(release["accepted_utc"], tz, ev["market_open"], ev["market_close"])
        entry, exit_ = trade_window(release["accepted_utc"], timing, trading_days, tz)
        status = "ok"
        if timing == "intraday":
            status = "excluded: released during the session [A3]"
        elif entry is None:
            status = "excluded: no session before or after in the data"
        rows.append({"ticker": ticker, "group": group, "accepted_utc": release["accepted_utc"],
                     "accepted_local": release["accepted_utc"].tz_convert(tz).strftime("%Y-%m-%d %H:%M"),
                     "timing": timing, "entry_session": entry, "exit_session": exit_, "status": status,
                     "periodic_form": release["periodic_form"]})
    table = pd.DataFrame(rows)
    if table.empty:
        return table
    local_day = table["accepted_utc"].dt.tz_convert(tz).dt.date
    keep = local_day >= pd.Timestamp(start).date()
    if end:
        keep &= local_day <= pd.Timestamp(end).date()
    return table[keep].reset_index(drop=True)
