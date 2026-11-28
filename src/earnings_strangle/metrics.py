"""Aggregation: means with bootstrap confidence intervals, hit rates and break-even transaction costs.

Returns are per event and per unit of money invested in that event (equal weight per event, no compounding).
The bootstrap resamples *events* with replacement; it treats events as independent, which overstates precision
if results cluster in time (e.g. one market-wide shock affecting several reports in the same week).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .products import OptionCosts, straddle_return


def bootstrap_mean(values: np.ndarray, samples: int, seed: int, confidence: float) -> tuple[float, float, float]:
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    if len(values) < 2:
        return (float(values.mean()) if len(values) else float("nan")), float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    means = rng.choice(values, size=(samples, len(values)), replace=True).mean(axis=1)
    alpha = (1 - confidence) / 2
    return float(values.mean()), float(np.quantile(means, alpha)), float(np.quantile(means, 1 - alpha))


def summarize(results: pd.DataFrame, config: dict, by: list[str]) -> pd.DataFrame:
    """Per group: events, realized vs implied move, straddle and knock-out returns with confidence intervals."""
    m = config["metrics"]
    h = config["costs"]["option_half_spread_pct"]
    ko = config["knockout"]
    ko_col = f"ko{ko['base_leverage']}_net_h{ko['half_spread_pct']:g}"
    rows = []
    for keys, part in results.groupby(by) if by else [((), results)]:
        keys = keys if isinstance(keys, tuple) else (keys,)
        straddle = part[f"straddle_net_h{h:g}"]
        mean, low, high = bootstrap_mean(straddle, m["bootstrap_samples"], m["bootstrap_seed"], m["confidence"])
        ko_mean, ko_low, ko_high = bootstrap_mean(part[ko_col], m["bootstrap_samples"], m["bootstrap_seed"],
                                                  m["confidence"])
        lev = ko["base_leverage"]
        rows.append({**dict(zip(by, keys)), "events": len(part),
                     "median_abs_move": part["abs_move"].median(), "median_implied_move": part["implied_move"].median(),
                     "share_move_above_implied": (part["move_ratio"] > 1).mean(),
                     "straddle_gross_mean": part["straddle_gross_return"].mean(),
                     "straddle_net_mean": mean, "straddle_net_ci_low": low, "straddle_net_ci_high": high,
                     "straddle_net_median": straddle.median(), "straddle_win_rate": (straddle > 0).mean(),
                     "ko_net_mean": ko_mean, "ko_net_ci_low": ko_low, "ko_net_ci_high": ko_high,
                     "ko_win_rate": (part[ko_col] > 0).mean(),
                     "ko_both_knocked_out": (part[f"ko{lev}_long_out"] & part[f"ko{lev}_short_out"]).mean()})
    return pd.DataFrame(rows)


def mean_straddle_return(results: pd.DataFrame, half_spread_pct: float, config: dict) -> float:
    costs_cfg = config["costs"]
    costs = OptionCosts(half_spread_pct, costs_cfg["option_min_half_spread_usd"], costs_cfg["option_commission_usd"],
                        costs_cfg["contract_multiplier"])
    returns = [straddle_return(r.call_entry, r.put_entry, r.call_exit, r.put_exit, costs)
               for r in results.itertuples()]
    return float(np.mean(returns)) if returns else float("nan")


def mean_ko_return(results: pd.DataFrame, leverage: int, half_spread_pct: float) -> float:
    """Net return from the stored gross return: net = (1 + gross)(1 - h)/(1 + h) - 1 [A10]."""
    h = half_spread_pct / 100
    gross = results[f"ko{leverage}_gross_return"].to_numpy(dtype=float)
    return float(np.mean((1 + gross) * (1 - h) / (1 + h) - 1)) if len(gross) else float("nan")


def breakeven_half_spread(func, low: float = 0.0, high: float = 60.0) -> float:
    """Half-spread (percent) at which the mean net return crosses zero.

    NaN if the mean return is already negative without costs (no break-even exists); inf if it stays positive
    up to ``high``.
    """
    f_low, f_high = func(low), func(high)
    if not np.isfinite(f_low) or f_low <= 0:
        return float("nan")
    if f_high > 0:
        return float("inf")
    for _ in range(60):
        mid = (low + high) / 2
        if func(mid) > 0:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def breakeven_table(results: pd.DataFrame, config: dict, by: list[str]) -> pd.DataFrame:
    """Largest half-spread at which the strategy still breaks even on average, per group."""
    rows = []
    for keys, part in results.groupby(by) if by else [((), results)]:
        keys = keys if isinstance(keys, tuple) else (keys,)
        row = {**dict(zip(by, keys)), "events": len(part),
               "straddle_mean_gross": mean_straddle_return(part, 0.0, {**config, "costs": {
                   **config["costs"], "option_min_half_spread_usd": 0.0, "option_commission_usd": 0.0}}),
               "straddle_breakeven_half_spread_pct": breakeven_half_spread(
                   lambda h, part=part: mean_straddle_return(part, h, config))}
        for leverage in config["knockout"]["leverages"]:
            row[f"ko{leverage}_mean_gross"] = mean_ko_return(part, leverage, 0.0)
            row[f"ko{leverage}_breakeven_half_spread_pct"] = breakeven_half_spread(
                lambda h, part=part, lev=leverage: mean_ko_return(part, lev, h))
        rows.append(row)
    return pd.DataFrame(rows)


def assign_split(dates: pd.Series, splits: dict) -> pd.Series:
    labels = pd.Series("none", index=dates.index, dtype=object)
    for name, (start, end) in splits.items():
        mask = pd.to_datetime(dates) >= pd.Timestamp(start)
        if end:
            mask &= pd.to_datetime(dates) <= pd.Timestamp(end)
        labels[mask] = name
    return labels
