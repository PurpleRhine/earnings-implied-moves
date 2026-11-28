"""End-to-end evaluation of one synthetic earnings event (no network access)."""

import datetime as dt

import pandas as pd
import pytest

from earnings_strangle.backtest import evaluate_event


def _bars(start_utc: str, minutes: int, price: float) -> pd.DataFrame:
    index = pd.date_range(start_utc, periods=minutes, freq="1min", tz="UTC")
    return pd.DataFrame({"open": price, "high": price, "low": price, "close": price, "volume": 100}, index=index)


def _synthetic_event():
    # Wednesday 29 Jan 2025 (EST = UTC-5): release after the close, exit Thursday 30 Jan.
    stock = pd.concat([_bars("2025-01-29 20:00", 60, 100.0),     # 15:00-15:59 ET at 100
                       _bars("2025-01-29 21:10", 60, 110.0),     # after-hours jump to 110
                       _bars("2025-01-30 14:30", 60, 110.0)])    # 09:30-10:29 ET at 110
    contracts = pd.DataFrame([
        {"symbol": "C100", "type": "call", "strike": 100.0, "expiration": dt.date(2025, 1, 31)},
        {"symbol": "P100", "type": "put", "strike": 100.0, "expiration": dt.date(2025, 1, 31)},
        {"symbol": "C105", "type": "call", "strike": 105.0, "expiration": dt.date(2025, 1, 31)},
        {"symbol": "P105", "type": "put", "strike": 105.0, "expiration": dt.date(2025, 1, 31)},
        {"symbol": "C110", "type": "call", "strike": 110.0, "expiration": dt.date(2025, 1, 31)},
        {"symbol": "P90", "type": "put", "strike": 90.0, "expiration": dt.date(2025, 1, 31)},
    ])
    options = {"C100": pd.concat([_bars("2025-01-29 20:30", 15, 3.0), _bars("2025-01-30 14:30", 30, 10.2)]),
               "P100": pd.concat([_bars("2025-01-29 20:30", 15, 3.0), _bars("2025-01-30 14:30", 30, 0.1)]),
               "C110": pd.concat([_bars("2025-01-29 20:30", 15, 0.5), _bars("2025-01-30 14:30", 30, 2.0)]),
               "P90": pd.concat([_bars("2025-01-29 20:30", 15, 0.5), _bars("2025-01-30 14:30", 30, 0.05)])}
    event = {"ticker": "TEST", "group": "tesla", "accepted_utc": pd.Timestamp("2025-01-29 21:05", tz="UTC"),
             "timing": "after_close", "entry_session": dt.date(2025, 1, 29), "exit_session": dt.date(2025, 1, 30),
             "status": "ok"}
    return event, stock, contracts, options


def test_evaluate_event_synthetic(config):
    event, stock, contracts, options = _synthetic_event()
    row = evaluate_event(event, stock, contracts, options, 0.04, config)
    assert row["spot_entry"] == 100.0 and row["spot_exit"] == 110.0
    assert row["realized_move"] == pytest.approx(0.10)
    assert row["implied_move"] == pytest.approx(0.06)
    assert row["move_ratio"] == pytest.approx(0.10 / 0.06)
    assert row["strike"] == 100.0
    assert row["days_to_expiry"] == 1                                # expires Friday 31 Jan
    assert row["straddle_gross_return"] == pytest.approx(10.3 / 6 - 1)
    assert row["straddle_net_h2.5"] < row["straddle_net_h0"] < row["straddle_gross_return"]
    assert 0 < row["iv_call_entry_bs"] < 10                         # MODEL [A9]
    # MODEL [A10]: the jump to 110 knocks out the short (barrier 101 / 105), the long pays S - K
    assert row["ko100_short_out"] and not row["ko100_long_out"]
    assert row["ko100_gross_return"] == pytest.approx((110 - 99) / 2 - 1)
    assert row["ko20_gross_return"] == pytest.approx((110 - 95) / 10 - 1)
    # PART 2 [A13, A14]: the 10 % jump beats the 6 % implied move, so selling loses
    assert row["short_straddle_net_h0"] < 0
    assert row["iron_fly_status"] == "ok"
    assert (row["wing_call_strike"], row["wing_put_strike"]) == (110.0, 90.0)     # width 6 -> first strikes beyond
    assert -1.0 <= row["iron_fly_net_h0"] < 0


def test_evaluate_event_rejects_illiquid_options(config):
    event, stock, contracts, options = _synthetic_event()
    options["P100"] = options["P100"].iloc[:0]
    with pytest.raises(ValueError, match="illiquid"):
        evaluate_event(event, stock, contracts, options, 0.04, config)
