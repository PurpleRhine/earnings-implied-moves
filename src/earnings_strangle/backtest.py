"""Per-event evaluation: realized vs implied move, option straddle with costs, modelled knock-out strangle.

``evaluate_event`` is a pure function of already loaded data (testable without network access);
``run_backtest`` fetches the data for every event and records why an event could not be evaluated.
Assumption tags [A..] refer to docs/assumptions.md.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

from . import sources
from .black_scholes import implied_vol, straddle_expected_move
from .products import (
    OptionCosts,
    iron_butterfly_return,
    knockout_strangle,
    local_time,
    price_at,
    realized_move,
    regular_hours,
    select_straddle,
    select_wings,
    short_straddle_return,
    straddle_return,
)


def _years_to_expiry(when: pd.Timestamp, expiry: dt.date, tz: str, day_count: int) -> float:
    expiry_close = local_time(expiry, "16:00", tz)
    return max((expiry_close - when).total_seconds(), 0.0) / (day_count * 86400)


def evaluate_event(event: dict, stock: pd.DataFrame, contracts: pd.DataFrame, option_bars: dict[str, pd.DataFrame],
                   rate: float, config: dict) -> dict:
    """All results for one earnings event. Raises ValueError with a reason if it cannot be evaluated."""
    tz = config["trade"]["timezone"]
    lookback = config["trade"]["price_lookback_minutes"]
    entry_ts = local_time(event["entry_session"], config["trade"]["entry_time"], tz)
    exit_ts = local_time(event["exit_session"], config["trade"]["exit_time"], tz)
    session_bars = regular_hours(stock, tz)

    spot_entry, spot_entry_time = price_at(session_bars, entry_ts, lookback)          # [A5] stock: last trade
    spot_exit, _ = price_at(session_bars, exit_ts, lookback)
    if not np.isfinite(spot_entry) or not np.isfinite(spot_exit):
        raise ValueError("no stock trade near entry or exit time")

    chosen = select_straddle(contracts, spot_entry, event["exit_session"])            # [A8]
    if chosen is None:
        raise ValueError("no call/put pair with a common strike expiring on/after the exit session")
    call, put = chosen
    prices = {}
    for leg, contract in (("call", call), ("put", put)):
        bars = option_bars.get(contract["symbol"], pd.DataFrame())
        prices[f"{leg}_entry"], _ = price_at(bars, entry_ts, lookback)                # [A5] option: last trade
        prices[f"{leg}_exit"], _ = price_at(bars, exit_ts, lookback)
    if not all(np.isfinite(v) and v > 0 for v in prices.values()):
        raise ValueError("no option trade near entry or exit time (illiquid contract) [A5]")

    straddle_entry = prices["call_entry"] + prices["put_entry"]
    move = realized_move(spot_entry, spot_exit)
    implied = straddle_expected_move(straddle_entry, spot_entry)                       # [A11]
    costs_cfg = config["costs"]
    gross = straddle_return(prices["call_entry"], prices["put_entry"], prices["call_exit"], prices["put_exit"],
                            OptionCosts(0.0, 0.0, 0.0, costs_cfg["contract_multiplier"]))

    bs = config["black_scholes"]
    years_entry = _years_to_expiry(entry_ts, call["expiration"], tz, bs["day_count"])
    years_exit = _years_to_expiry(exit_ts, call["expiration"], tz, bs["day_count"])
    iv = {f"iv_{leg}_{when}_bs": implied_vol(prices[f"{leg}_{when}"], spot, float(call["strike"]), years, rate, leg,
                                             bs["dividend_yield"])                    # MODEL [A9]
          for leg in ("call", "put")
          for when, spot, years in (("entry", spot_entry, years_entry), ("exit", spot_exit, years_exit))}

    row = {**event, "spot_entry": spot_entry, "spot_entry_time": spot_entry_time, "spot_exit": spot_exit,
           "realized_move": move, "abs_move": abs(move), "implied_move": implied,
           "move_ratio": abs(move) / implied if implied > 0 else float("nan"),
           "strike": float(call["strike"]), "expiration": call["expiration"],
           "days_to_expiry": (call["expiration"] - event["exit_session"]).days,
           "call_symbol": call["symbol"], "put_symbol": put["symbol"], **prices,
           "straddle_entry": straddle_entry, "straddle_gross_return": gross, "rate": rate, **iv}
    for h in costs_cfg["option_half_spread_grid"]:                                     # [A6] sensitivity
        costs = OptionCosts(h, costs_cfg["option_min_half_spread_usd"], costs_cfg["option_commission_usd"],
                            costs_cfg["contract_multiplier"])
        row[f"straddle_net_h{h:g}"] = straddle_return(prices["call_entry"], prices["put_entry"],
                                                      prices["call_exit"], prices["put_exit"], costs)

    row.update(_short_volatility(prices, call, contracts, option_bars, implied * spot_entry, entry_ts, exit_ts,
                                 lookback, config))

    ko = config["knockout"]                                                            # MODEL [A10]
    path = stock[(stock.index >= entry_ts) & (stock.index < exit_ts)]
    if ko["barrier_observation"] == "regular_hours":
        path = regular_hours(path, tz)
    for leverage in ko["leverages"]:
        base = knockout_strangle(path, spot_entry, spot_exit, leverage, 0.0, ko["premium_pct"])
        row[f"ko{leverage}_long_out"] = base.long_knocked_out
        row[f"ko{leverage}_short_out"] = base.short_knocked_out
        row[f"ko{leverage}_gross_return"] = base.gross_return
        for h in ko["half_spread_grid"]:
            row[f"ko{leverage}_net_h{h:g}"] = knockout_strangle(path, spot_entry, spot_exit, leverage, h,
                                                                ko["premium_pct"]).net_return
    return row


def _short_volatility(prices: dict, call: pd.Series, contracts: pd.DataFrame, option_bars: dict, move_usd: float,
                      entry_ts: pd.Timestamp, exit_ts: pd.Timestamp, lookback: int, config: dict) -> dict:
    """PART 2, POST-HOC: short straddle [A13] and iron butterfly [A14] from observed trades."""
    c = config["costs"]
    strike = float(call["strike"])
    out = {}
    for h in c["option_half_spread_grid"]:
        costs = OptionCosts(h, c["option_min_half_spread_usd"], c["option_commission_usd"], c["contract_multiplier"])
        out[f"short_straddle_net_h{h:g}"] = short_straddle_return(prices["call_entry"], prices["put_entry"],
                                                                  prices["call_exit"], prices["put_exit"], costs)
    out.update({"wing_call_strike": np.nan, "wing_put_strike": np.nan, "wing_call_symbol": None,
                "wing_put_symbol": None, "wing_call_entry": np.nan, "wing_put_entry": np.nan,
                "wing_call_exit": np.nan, "wing_put_exit": np.nan, "iron_fly_status": "no wing contracts listed"})
    wings = select_wings(contracts, call["expiration"], strike,
                         config["short_volatility"]["wing_multiple"] * move_usd)
    if wings is None:
        return out
    for leg, contract in zip(("wing_call", "wing_put"), wings):
        bars = option_bars.get(contract["symbol"], pd.DataFrame())
        out[f"{leg}_strike"], out[f"{leg}_symbol"] = float(contract["strike"]), contract["symbol"]
        out[f"{leg}_entry"], _ = price_at(bars, entry_ts, lookback)                     # [A5]
        out[f"{leg}_exit"], _ = price_at(bars, exit_ts, lookback)
    if not all(np.isfinite(out[f"{leg}_{w}"]) for leg in ("wing_call", "wing_put") for w in ("entry", "exit")):
        out["iron_fly_status"] = "no wing trade near entry or exit [A5]"
        return out
    out["iron_fly_status"] = "ok"
    exit_value = prices["call_exit"] + prices["put_exit"] - out["wing_call_exit"] - out["wing_put_exit"]
    out["iron_fly_exit_capped"] = bool(exit_value > max(out["wing_call_strike"] - strike,
                                                         strike - out["wing_put_strike"]))
    for h in c["option_half_spread_grid"]:
        costs = OptionCosts(h, c["option_min_half_spread_usd"], c["option_commission_usd"], c["contract_multiplier"])
        out[f"iron_fly_net_h{h:g}"] = iron_butterfly_return(
            {"call": prices["call_entry"], "put": prices["put_entry"],
             "wing_call": out["wing_call_entry"], "wing_put": out["wing_put_entry"]},
            {"call": prices["call_exit"], "put": prices["put_exit"],
             "wing_call": out["wing_call_exit"], "wing_put": out["wing_put_exit"]},
            strike, out["wing_call_strike"], out["wing_put_strike"], costs)
    return out


def fetch_event_data(event: dict, ticker: str, clients, config: dict) -> tuple[pd.DataFrame, pd.DataFrame,
                                                                               dict[str, pd.DataFrame]]:
    """Stock minute bars around the event, the option chain, and minute bars of the chosen straddle."""
    market, trading, paper = clients
    tz = config["trade"]["timezone"]
    start = local_time(event["entry_session"], "04:00", tz)
    end = local_time(event["exit_session"], "20:00", tz)
    stock = sources.stock_bars(market, config, ticker, start, end)
    exit_session = event["exit_session"]
    contracts = sources.option_contracts(trading, config, paper, ticker, str(exit_session),
                                         str(exit_session + dt.timedelta(days=config["trade"]["max_days_to_expiry"])))
    entry_ts = local_time(event["entry_session"], config["trade"]["entry_time"], tz)
    spot, _ = price_at(regular_hours(stock, tz), entry_ts, config["trade"]["price_lookback_minutes"])
    chosen = select_straddle(contracts, spot, exit_session) if np.isfinite(spot) else None
    bars = {}
    if chosen is not None:
        window = (local_time(event["entry_session"], "09:30", tz), local_time(exit_session, "16:00", tz))
        bars = sources.option_bars(market, config, [chosen[0]["symbol"], chosen[1]["symbol"]], *window)
        lookback = config["trade"]["price_lookback_minutes"]
        straddle = sum(price_at(bars.get(leg["symbol"], pd.DataFrame()), entry_ts, lookback)[0] for leg in chosen)
        if np.isfinite(straddle):                                       # [A14] wings depend on the implied move
            wings = select_wings(contracts, chosen[0]["expiration"], float(chosen[0]["strike"]),
                                 config["short_volatility"]["wing_multiple"] * straddle)
            if wings is not None:
                bars.update(sources.option_bars(market, config, [w["symbol"] for w in wings], *window))
    return stock, contracts, bars


def run_backtest(events: pd.DataFrame, config: dict, root: Path, refresh: bool = False) -> pd.DataFrame:
    """Evaluate every usable event; failures are kept with their reason in ``status``."""
    clients = sources.alpaca_clients(config, root, refresh)
    rates = sources.risk_free_rate(config, root)
    rows = []
    for event in events.to_dict("records"):
        if event["status"] != "ok":
            rows.append(event)
            continue
        try:
            stock, contracts, bars = fetch_event_data(event, event["ticker"], clients, config)
            rate = float(rates.asof(pd.Timestamp(event["entry_session"])))
            row = evaluate_event(event, stock, contracts, bars, rate, config)
            base_h = config["costs"]["option_half_spread_pct"]
            for clock in config["trade"]["exit_time_sensitivity"]:          # [A4] exit-time sensitivity
                variant = {**config, "trade": {**config["trade"], "exit_time": clock}}
                try:
                    alt = evaluate_event(event, stock, contracts, bars, rate, variant)
                    alt = {**alt, "short_straddle": alt[f"short_straddle_net_h{base_h:g}"],
                           "iron_fly": alt.get(f"iron_fly_net_h{base_h:g}", float("nan"))}
                except ValueError:
                    alt = {f"straddle_net_h{base_h:g}": float("nan"), "short_straddle": float("nan"),
                           "iron_fly": float("nan")}
                suffix = clock.replace(":", "")
                row[f"straddle_net_exit_{suffix}"] = alt[f"straddle_net_h{base_h:g}"]
                row[f"short_straddle_net_exit_{suffix}"] = alt["short_straddle"]
                row[f"iron_fly_net_exit_{suffix}"] = alt["iron_fly"]
            rows.append(row)
        except (ValueError, sources.DataUnavailableError) as error:
            rows.append({**event, "status": f"excluded: {error}"})
    return pd.DataFrame(rows)
