"""[A5]-[A8] option straddle with costs and MODEL [A10] knock-out strangle."""

import datetime as dt

import pandas as pd
import pytest

from earnings_strangle.products import OptionCosts, knockout_strangle, price_at, select_straddle, straddle_return


def bars(start: str, prices: list[float], low=None, high=None) -> pd.DataFrame:
    index = pd.date_range(start, periods=len(prices), freq="1min", tz="UTC")
    return pd.DataFrame({"open": prices, "high": high or prices, "low": low or prices, "close": prices}, index=index)


def test_price_at_uses_last_trade_inside_lookback():
    frame = bars("2025-01-29 20:00", [10.0, 11.0, 12.0])            # 20:00, 20:01, 20:02 UTC
    when = pd.Timestamp("2025-01-29 20:02", tz="UTC")
    price, stamp = price_at(frame, when, 30)
    assert price == 11.0                                             # bar starting at 'when' is not yet known
    assert stamp == pd.Timestamp("2025-01-29 20:01", tz="UTC")


def test_price_at_returns_nan_when_no_trade_in_window():
    frame = bars("2025-01-29 18:00", [10.0])
    price, stamp = price_at(frame, pd.Timestamp("2025-01-29 20:00", tz="UTC"), 30)
    assert price != price and stamp is None


def _chain() -> pd.DataFrame:
    rows = []
    for expiry in (dt.date(2025, 1, 29), dt.date(2025, 1, 31), dt.date(2025, 2, 7)):
        for strike in (95.0, 100.0, 105.0):
            for kind in ("call", "put"):
                rows.append({"symbol": f"X{expiry:%y%m%d}{kind[0].upper()}{strike:g}", "type": kind,
                             "strike": strike, "expiration": expiry})
    rows.append({"symbol": "ONLYCALL", "type": "call", "strike": 102.0, "expiration": dt.date(2025, 1, 31)})
    return pd.DataFrame(rows)


def test_select_straddle_nearest_expiry_after_exit_and_common_strike():
    call, put = select_straddle(_chain(), 101.9, dt.date(2025, 1, 30))
    assert call["expiration"] == put["expiration"] == dt.date(2025, 1, 31)
    assert call["strike"] == put["strike"] == 100.0                  # 102 has no put
    assert (call["type"], put["type"]) == ("call", "put")


def test_select_straddle_none_without_expiry_after_exit():
    assert select_straddle(_chain(), 100.0, dt.date(2025, 3, 1)) is None


def test_option_costs_percentage_minimum_and_commission():
    costs = OptionCosts(2.5, 0.01, 0.65, 100)
    assert costs.buy(2.0) == pytest.approx(205.65)
    assert costs.sell(2.0) == pytest.approx(194.35)
    assert costs.buy(0.10) == pytest.approx(11.65)                   # 2.5 % = 0.25 cent < 1 cent minimum
    assert costs.sell(0.005) == pytest.approx(-0.65)                 # worthless option: only commission


def test_straddle_return_without_costs():
    free = OptionCosts(0.0, 0.0, 0.0, 100)
    assert straddle_return(3.0, 3.0, 10.2, 0.1, free) == pytest.approx(10.3 / 6 - 1)


def test_knockout_strangle_short_knocked_out_long_pays():
    path = bars("2025-01-29 21:00", [100.0, 104.0, 110.0])
    result = knockout_strangle(path, 100.0, 110.0, leverage=100, half_spread_pct=0.0)
    assert result.short_knocked_out and not result.long_knocked_out
    assert result.gross_return == pytest.approx((110 - 99) / 2 - 1)   # entry value 2 x S/L = 2


def test_knockout_strangle_both_knocked_out_loses_everything():
    path = bars("2025-01-29 21:00", [100.0, 100.0], low=[98.5, 100.0], high=[100.0, 101.5])
    result = knockout_strangle(path, 100.0, 100.0, leverage=100, half_spread_pct=1.0)
    assert result.long_knocked_out and result.short_knocked_out
    assert result.gross_return == pytest.approx(-1.0) and result.net_return == pytest.approx(-1.0)


def test_knockout_strangle_spread_formula():
    path = bars("2025-01-29 21:00", [100.0, 103.0])
    result = knockout_strangle(path, 100.0, 103.0, leverage=20, half_spread_pct=2.0)
    gross = (103 - 95 + 105 - 103) / 10 - 1                            # no barrier touched
    assert result.gross_return == pytest.approx(gross)
    assert result.net_return == pytest.approx((1 + gross) * 0.98 / 1.02 - 1)


def test_knockout_rejects_leverage_one():
    with pytest.raises(ValueError):
        knockout_strangle(bars("2025-01-29 21:00", [100.0]), 100.0, 100.0, leverage=1, half_spread_pct=0.0)


# ---------------------------------------------------------------- part 2: short volatility [A13, A14]

from earnings_strangle.products import iron_butterfly_return, select_wings, short_straddle_return  # noqa: E402

FREE = OptionCosts(0.0, 0.0, 0.0, 100)


def test_short_straddle_is_mirror_of_long_without_costs():
    assert short_straddle_return(3.0, 3.0, 1.0, 0.5, FREE) == pytest.approx((6.0 - 1.5) / 6.0)
    assert short_straddle_return(3.0, 3.0, 10.2, 0.1, FREE) == pytest.approx(-straddle_return(3.0, 3.0, 10.2, 0.1,
                                                                                              FREE))


def test_short_straddle_pays_costs_on_both_sides():
    assert short_straddle_return(3.0, 3.0, 1.0, 0.5, OptionCosts(2.5, 0.01, 0.65, 100)) < 0.75


def test_select_wings_first_strike_beyond_the_width():
    call, put = select_wings(_chain(), dt.date(2025, 1, 31), 100.0, 4.0)
    assert (call["strike"], put["strike"]) == (105.0, 95.0)
    assert select_wings(_chain(), dt.date(2025, 1, 31), 100.0, 6.0) is None      # no strike >= 106 listed


def test_iron_butterfly_return_on_maximum_loss():
    entry = {"call": 3.0, "put": 3.0, "wing_call": 1.0, "wing_put": 1.0}     # credit 4 per share
    calm = {"call": 1.0, "put": 0.5, "wing_call": 0.1, "wing_put": 0.1}       # debit 1.3
    assert iron_butterfly_return(entry, calm, 100.0, 106.0, 94.0, FREE) == pytest.approx((400 - 130) / (600 - 400))
    crash = {"call": 0.0, "put": 15.0, "wing_call": 0.0, "wing_put": 9.0}     # put spread at full width
    assert iron_butterfly_return(entry, crash, 100.0, 106.0, 94.0, FREE) == pytest.approx(-1.0)
    stale = {"call": 0.0, "put": 20.0, "wing_call": 0.0, "wing_put": 2.0}     # 18 > width 6: stale last trades
    assert iron_butterfly_return(entry, stale, 100.0, 106.0, 94.0, FREE) == pytest.approx(-1.0)
