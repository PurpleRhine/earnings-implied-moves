"""Instruments: prices at a point in time, the option straddle with costs, and the knock-out strangle model.

Option straddle (traded prices + cost ASSUMPTIONS):
    [A5] price of an option at time T = close of the last 1-minute bar (= last trade) within the lookback window
         before T. Alpaca has no historical bid/ask quotes, so the traded price stands in for the mid price.
    [A6] buying pays price x (1 + h) and selling receives price x (1 - h), h = half-spread in percent, at least
         ``min_half_spread_usd`` per option. h is varied in the sensitivity analysis because it is not observed.
    [A7] commission per contract and side.
    [A8] contract choice at entry: nearest expiry on or after the exit session, strike closest to the stock price at
         entry; call and put share the strike.

Knock-out strangle (fully MODELLED [A10], no product prices are used):
    One long and one short knock-out with leverage L, bought with equal money at entry.
    * strike = barrier = S_entry x (1 - 1/L) for the long, S_entry x (1 + 1/L) for the short
      -> at entry each product is worth |S - K| = S/L (intrinsic value, plus an optional issuer premium)
    * classic knock-out: if the stock touches the barrier the product expires worthless (no residual value)
    * barrier observed on 1-minute highs and lows of all stock prints between entry and exit, incl. pre- and
      after-market (``all_prints``), or regular hours only (``regular_hours``)
    * financing costs over one night, issuer ratio and EUR/USD conversion are ignored (values in USD)
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


def price_at(bars: pd.DataFrame, when: pd.Timestamp, lookback_minutes: int) -> tuple[float, pd.Timestamp | None]:
    """Close of the last bar starting within [when - lookback, when) [A5]; (NaN, None) if there is none."""
    if bars.empty:
        return float("nan"), None
    window = bars[(bars.index >= when - pd.Timedelta(minutes=lookback_minutes)) & (bars.index < when)]
    if window.empty:
        return float("nan"), None
    return float(window["close"].iloc[-1]), window.index[-1]


def select_straddle(contracts: pd.DataFrame, spot: float, exit_session) -> tuple[pd.Series, pd.Series] | None:
    """Call and put with the nearest expiry on/after the exit session and the strike closest to spot [A8]."""
    eligible = contracts[contracts["expiration"] >= exit_session]
    if eligible.empty:
        return None
    expiry = eligible["expiration"].min()
    same = eligible[eligible["expiration"] == expiry]
    calls, puts = same[same["type"] == "call"], same[same["type"] == "put"]
    common = sorted(set(calls["strike"]) & set(puts["strike"]))
    if not common:
        return None
    strike = min(common, key=lambda k: (abs(k - spot), k))
    return calls[calls["strike"] == strike].iloc[0], puts[puts["strike"] == strike].iloc[0]


@dataclass(frozen=True)
class OptionCosts:
    half_spread_pct: float
    min_half_spread_usd: float
    commission_usd: float
    multiplier: int = 100

    def buy(self, price: float) -> float:
        """Cash paid per contract [A6, A7]."""
        half = max(price * self.half_spread_pct / 100, self.min_half_spread_usd)
        return (price + half) * self.multiplier + self.commission_usd

    def sell(self, price: float) -> float:
        """Cash received per contract [A6, A7] (never below zero)."""
        half = max(price * self.half_spread_pct / 100, self.min_half_spread_usd)
        return max(price - half, 0.0) * self.multiplier - self.commission_usd


def straddle_return(call_entry: float, put_entry: float, call_exit: float, put_exit: float,
                    costs: OptionCosts) -> float:
    """Net return of one long straddle bought at entry and sold at exit."""
    paid = costs.buy(call_entry) + costs.buy(put_entry)
    received = costs.sell(call_exit) + costs.sell(put_exit)
    return received / paid - 1.0


def short_straddle_return(call_entry: float, put_entry: float, call_exit: float, put_exit: float,
                          costs: OptionCosts) -> float:
    """[A13] Sell the straddle at entry, buy it back at exit; P&L relative to the premium received."""
    received = costs.sell(call_entry) + costs.sell(put_entry)
    paid = costs.buy(call_exit) + costs.buy(put_exit)
    return (received - paid) / received if received > 0 else float("nan")


def select_wings(contracts: pd.DataFrame, expiration, strike: float,
                 width: float) -> tuple[pd.Series, pd.Series] | None:
    """[A14] Protective call at the first strike >= strike + width and put at the first strike <= strike - width."""
    same = contracts[contracts["expiration"] == expiration]
    calls = same[(same["type"] == "call") & (same["strike"] >= strike + width)]
    puts = same[(same["type"] == "put") & (same["strike"] <= strike - width)]
    if calls.empty or puts.empty or width <= 0:
        return None
    return calls.loc[calls["strike"].idxmin()], puts.loc[puts["strike"].idxmax()]


def iron_butterfly_return(entry: dict, exit_: dict, strike: float, wing_call_strike: float, wing_put_strike: float,
                          costs: OptionCosts) -> float:
    """[A14] Short call + put at ``strike``, long wings; P&L relative to the maximum loss.

    ``entry``/``exit_`` hold prices for the keys call, put, wing_call, wing_put.
    """
    credit = (costs.sell(entry["call"]) + costs.sell(entry["put"])
              - costs.buy(entry["wing_call"]) - costs.buy(entry["wing_put"]))
    debit = (costs.buy(exit_["call"]) + costs.buy(exit_["put"])
             - costs.sell(exit_["wing_call"]) - costs.sell(exit_["wing_put"]))
    width = max(wing_call_strike - strike, strike - wing_put_strike) * costs.multiplier
    # A closed butterfly can never cost more than its widest wing; a higher debit comes from last trades of the
    # four legs at different moments [A5], not from a price anyone could trade at. Capped at the wing width.
    debit = min(debit, width)
    max_loss = width - credit
    return (credit - debit) / max_loss if max_loss > 0 else float("nan")


@dataclass(frozen=True)
class KnockoutResult:
    long_knocked_out: bool
    short_knocked_out: bool
    gross_return: float
    net_return: float


def knockout_strangle(path: pd.DataFrame, spot_entry: float, spot_exit: float, leverage: float,
                      half_spread_pct: float, premium_pct: float = 0.0) -> KnockoutResult:
    """MODEL [A10]: equal-money long + short knock-out with leverage L held from entry to exit.

    ``path`` holds the stock bars between entry and exit used for barrier monitoring (high/low per bar).
    """
    if leverage <= 1:
        raise ValueError("leverage must be > 1")
    long_strike = spot_entry * (1 - 1 / leverage)
    short_strike = spot_entry * (1 + 1 / leverage)
    low = min(path["low"].min(), spot_exit) if not path.empty else spot_exit
    high = max(path["high"].max(), spot_exit) if not path.empty else spot_exit
    long_out, short_out = low <= long_strike, high >= short_strike
    entry_value = 2 * (spot_entry / leverage) * (1 + premium_pct / 100)          # both legs, same money
    long_exit = 0.0 if long_out else max(spot_exit - long_strike, 0.0)
    short_exit = 0.0 if short_out else max(short_strike - spot_exit, 0.0)
    exit_value = long_exit + short_exit
    gross = exit_value / entry_value - 1.0
    h = half_spread_pct / 100
    net = exit_value * (1 - h) / (entry_value * (1 + h)) - 1.0
    return KnockoutResult(bool(long_out), bool(short_out), float(gross), float(net))


def regular_hours(bars: pd.DataFrame, tz: str, open_: str = "09:30", close: str = "16:00") -> pd.DataFrame:
    """Bars inside the regular session (New York time)."""
    if bars.empty:
        return bars
    clock = bars.index.tz_convert(tz).strftime("%H:%M")
    return bars[(clock >= open_) & (clock < close)]


def session_dates(daily_bars: pd.DataFrame, tz: str) -> list:
    """Regular trading sessions of a stock from its daily bars (Alpaca daily bars start at 04:00 or 05:00 UTC)."""
    if daily_bars.empty:
        return []
    return sorted(set(daily_bars.index.tz_convert(tz).date))


def local_time(session, clock: str, tz: str) -> pd.Timestamp:
    hour, minute = (int(x) for x in clock.split(":"))
    return pd.Timestamp(session.year, session.month, session.day, hour, minute).tz_localize(tz).tz_convert("UTC")


def realized_move(spot_entry: float, spot_exit: float) -> float:
    return spot_exit / spot_entry - 1.0 if spot_entry > 0 else float("nan")


def safe_mean(values) -> float:
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    return float(values.mean()) if len(values) else float("nan")
