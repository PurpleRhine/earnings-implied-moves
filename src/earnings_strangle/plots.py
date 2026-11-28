"""Result figures. Every figure names its data source, period and the assumptions it depends on.

Colours: one fixed hue per stock group (colour-blind checked as a set of three); costs and leverage levels are
ordered and use one hue in light-to-dark steps. Model-based content is labelled MODEL with its assumption tag.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

INK, INK_2, GRID, SURFACE = "#191919", "#666666", "#e6e6e6", "#ffffff"
GROUP_COLORS = {"tesla": "#257de0", "biotech": "#f47230", "pharma": "#00b894"}
STRADDLE_COLOR, KO_COLOR = "#257de0", "#f47230"
SOURCE = "Sources: SEC EDGAR (8-K timestamps), Alpaca (US stock and option trades). Historical study, not advice."

plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE, "font.size": 9.5,
    "axes.titlesize": 10.5, "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.edgecolor": "#bbbbbb",
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "axes.axisbelow": True,
    "grid.color": GRID, "grid.linewidth": 0.6, "xtick.color": INK_2, "ytick.color": INK_2, "text.color": INK,
    "axes.labelcolor": INK, "legend.frameon": False, "legend.fontsize": 8.5,
})


def save(fig: plt.Figure, path: Path, dpi: int = 200) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    return path


def _footer(fig: plt.Figure, text: str) -> None:
    fig.text(0.0, -0.02, text, fontsize=7.5, color=INK_2, ha="left", va="top")


def plot_realized_vs_implied(results: pd.DataFrame, period: str) -> plt.Figure:
    """1. Did the stock move more than the options implied?"""
    fig, ax = plt.subplots(figsize=(7.5, 6.2))
    for group, part in results.groupby("group"):
        ax.scatter(part["implied_move"] * 100, part["abs_move"] * 100, s=22, color=GROUP_COLORS.get(group, INK_2),
                   edgecolor=SURFACE, linewidth=0.5, alpha=0.85,
                   label=f"{group} (n={len(part)}, {(part['move_ratio'] > 1).mean():.0%} above)")
    limit = max(results["implied_move"].max(), results["abs_move"].max()) * 100 * 1.08
    ax.plot([0, limit], [0, limit], color=INK, linewidth=0.9, linestyle="--", label="move = implied move")
    ax.set_xlim(0, limit)
    ax.set_ylim(0, limit)
    ax.set_xlabel("Implied move before the release, % (ATM straddle / stock price) [A11]")
    ax.set_ylabel("Realized absolute move, entry to exit, %")
    ax.set_title("Realized vs option-implied earnings moves")
    ax.legend(loc="upper left")
    fig.tight_layout()
    _footer(fig, f"{SOURCE} Points above the line: the stock moved more than the options priced. {period}.")
    return fig


def plot_return_distributions(results: pd.DataFrame, straddle_col: str, ko_col: str, labels: tuple[str, str],
                              period: str) -> plt.Figure:
    """2. Distribution of per-event net returns: option straddle vs modelled knock-out strangle."""
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), sharey=False)
    for ax, column, color, label in ((axes[0], straddle_col, STRADDLE_COLOR, labels[0]),
                                     (axes[1], ko_col, KO_COLOR, labels[1])):
        values = results[column].dropna() * 100
        clipped = values.clip(upper=values.quantile(0.98))
        ax.hist(clipped, bins=40, color=color, alpha=0.85)
        ax.axvline(values.mean(), color=INK, linewidth=1.2, label=f"mean {values.mean():+.1f} %")
        ax.axvline(values.median(), color=INK_2, linewidth=1.0, linestyle="--", label=f"median {values.median():+.1f} %")
        ax.axvline(0, color=INK_2, linewidth=0.6)
        ax.set_xlabel("Net return per event, % (top 2 % clipped for display)")
        ax.set_ylabel("Events")
        ax.set_title(label)
        ax.legend(loc="upper right")
    fig.suptitle("Per-event net returns", x=0.0, ha="left", fontsize=12, fontweight="bold")
    fig.tight_layout()
    _footer(fig, f"{SOURCE} Right panel is a MODEL [A10]: no knock-out prices were observed. {period}.")
    return fig


def plot_cost_breakeven(curves: pd.DataFrame, period: str) -> plt.Figure:
    """3. Mean net return as a function of the assumed half-spread [A6, A10]."""
    fig, ax = plt.subplots(figsize=(10, 4.6))
    ax.plot(curves.index, curves["straddle"] * 100, color=STRADDLE_COLOR, linewidth=2.0, marker="o", markersize=4,
            label="Option straddle (traded prices) [A5-A7]")
    ko_cols = [c for c in curves.columns if c.startswith("ko")]
    shades = plt.get_cmap("Oranges")(np.linspace(0.45, 0.9, len(ko_cols)))
    for shade, column in zip(shades, ko_cols):
        ax.plot(curves.index, curves[column] * 100, color=shade, linewidth=1.6, marker="o", markersize=3.5,
                label=f"Knock-out strangle, leverage {column[2:]} (MODEL [A10])")
    ax.axhline(0, color=INK, linewidth=0.8)
    ax.set_xlabel("Assumed half-spread per side, % of the instrument price")
    ax.set_ylabel("Mean net return per event, %")
    ax.set_title("How much spread can each strategy afford?")
    ax.legend(loc="upper right")
    fig.tight_layout()
    _footer(fig, f"{SOURCE} Spreads are assumptions: Alpaca provides no historical quotes. {period}.")
    return fig


def plot_by_group(summary: pd.DataFrame, period: str) -> plt.Figure:
    """4. Mean net return with 95 % bootstrap interval, by stock group and chronological split."""
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), sharey=False)
    for ax, prefix, title in ((axes[0], "straddle_net", "Option straddle (base costs)"),
                              (axes[1], "ko_net", "Knock-out strangle (MODEL [A10], base costs)")):
        labels = [f"{g}\n{s}\n(n={n})" for g, s, n in zip(summary["group"], summary["split"], summary["events"])]
        x = np.arange(len(summary))
        means = summary[f"{prefix}_mean"] * 100
        low = (summary[f"{prefix}_mean"] - summary[f"{prefix}_ci_low"]) * 100
        high = (summary[f"{prefix}_ci_high"] - summary[f"{prefix}_mean"]) * 100
        colors = [GROUP_COLORS.get(g, INK_2) for g in summary["group"]]
        ax.bar(x, means, 0.6, color=colors, alpha=0.9)
        ax.errorbar(x, means, yerr=[low, high], fmt="none", ecolor=INK, elinewidth=1.0, capsize=3)
        ax.axhline(0, color=INK, linewidth=0.8)
        ax.set_xticks(x, labels, fontsize=8)
        ax.set_ylabel("Mean net return per event, %")
        ax.set_title(title)
        ax.grid(axis="x", visible=False)
    fig.suptitle("Results by group and period, with 95 % bootstrap intervals", x=0.0, ha="left", fontsize=12,
                 fontweight="bold")
    fig.tight_layout()
    _footer(fig, f"{SOURCE} Intervals treat events as independent. {period}.")
    return fig


def plot_iv_crush(results: pd.DataFrame, period: str) -> plt.Figure:
    """5. MODEL [A9]: Black-Scholes implied volatility before vs after the release."""
    fig, ax = plt.subplots(figsize=(7.5, 6.2))
    before = results[["iv_call_entry_bs", "iv_put_entry_bs"]].mean(axis=1) * 100
    after = results[["iv_call_exit_bs", "iv_put_exit_bs"]].mean(axis=1) * 100
    for group in results["group"].unique():
        mask = results["group"] == group
        ax.scatter(before[mask], after[mask], s=22, color=GROUP_COLORS.get(group, INK_2), edgecolor=SURFACE,
                   linewidth=0.5, alpha=0.85, label=group)
    valid = before.notna() & after.notna()
    limit = float(np.nanquantile(pd.concat([before[valid], after[valid]]), 0.98)) * 1.1 if valid.any() else 100
    ax.plot([0, limit], [0, limit], color=INK, linewidth=0.9, linestyle="--", label="no change")
    ax.set_xlim(0, limit)
    ax.set_ylim(0, limit)
    ax.set_xlabel("Implied volatility at entry, % p.a. (Black-Scholes)")
    ax.set_ylabel("Implied volatility at exit, % p.a. (Black-Scholes)")
    ax.set_title("Volatility crush after earnings - MODEL [A9]")
    ax.legend(loc="upper left")
    share = (after[valid] < before[valid]).mean() if valid.any() else float("nan")
    fig.tight_layout()
    _footer(fig, f"{SOURCE} {share:.0%} of events below the line. European Black-Scholes, no dividends. {period}.")
    return fig


def plot_example_event(event: pd.Series, path: pd.DataFrame, leverage: int, tz: str) -> plt.Figure:
    """6. One event: stock path between entry and exit with the knock-out barriers [A10]."""
    fig, ax = plt.subplots(figsize=(10, 4.4))
    local = path.index.tz_convert(tz)
    ax.plot(local, path["close"], color=INK, linewidth=1.0, label="Stock, 1-minute trades incl. extended hours")
    spot = event["spot_entry"]
    for level, label, color in ((spot * (1 + 1 / leverage), f"Short knock-out barrier (+{100 / leverage:g} %)", KO_COLOR),
                                (spot * (1 - 1 / leverage), f"Long knock-out barrier (-{100 / leverage:g} %)", KO_COLOR),
                                (event["strike"], "Straddle strike", STRADDLE_COLOR)):
        ax.axhline(level, color=color, linewidth=1.0, linestyle="--", label=label)
    ax.axvline(pd.Timestamp(event["accepted_utc"]).tz_convert(tz), color=INK_2, linewidth=0.8, linestyle=":",
               label=f"8-K accepted {event['accepted_local']} [A2]")
    ax.set_ylabel("USD")
    ax.set_xlabel(f"Local time ({tz})")
    ax.set_title(f"{event['ticker']} earnings, entry {event['entry_session']} -> exit {event['exit_session']}: "
                 f"move {event['realized_move']:+.1%}, implied {event['implied_move']:.1%}")
    ax.legend(loc="best", fontsize=7.5)
    fig.tight_layout()
    _footer(fig, SOURCE)
    return fig


def _short_color(label: str) -> str:
    base = STRADDLE_COLOR if label.startswith("short straddle") else KO_COLOR
    light = "10:00" in label
    return base if not light else {STRADDLE_COLOR: "#8fbcf0", KO_COLOR: "#f9b88a"}[base]


def plot_short_strategies(results: pd.DataFrame, columns: dict[str, str], by_split: pd.DataFrame,
                          period: str) -> plt.Figure:
    """7. PART 2, POST-HOC: cumulative per-event return and mean by split for the short strategies [A13, A14]."""
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.6), gridspec_kw={"width_ratios": [1.4, 1]})
    ordered = results.sort_values("accepted_utc")
    for label, column in columns.items():
        part = ordered[np.isfinite(ordered[column].astype(float))]
        axes[0].plot(pd.to_datetime(part["entry_session"]), part[column].cumsum() * 100, color=_short_color(label),
                     linewidth=1.6, label=f"{label} (n={len(part)})")
    axes[0].axhline(0, color=INK, linewidth=0.8)
    axes[0].set_ylabel("Cumulative sum of per-event returns, %")
    axes[0].set_title("One equal-sized trade per event, in date order")
    axes[0].legend(loc="lower left", fontsize=7.5)

    splits = list(dict.fromkeys(by_split["split"]))
    labels = list(columns)
    width = 0.8 / len(labels)
    for i, label in enumerate(labels):
        rows = by_split[by_split["strategy"] == label].set_index("split").reindex(splits)
        x = np.arange(len(splits)) + (i - (len(labels) - 1) / 2) * width
        axes[1].bar(x, rows["mean"] * 100, width * 0.9, color=_short_color(label))
        axes[1].errorbar(x, rows["mean"] * 100, yerr=[(rows["mean"] - rows["ci_low"]) * 100,
                                                      (rows["ci_high"] - rows["mean"]) * 100],
                         fmt="none", ecolor=INK, elinewidth=0.9, capsize=2.5)
    axes[1].axhline(0, color=INK, linewidth=0.8)
    axes[1].set_xticks(np.arange(len(splits)), splits)
    axes[1].set_ylabel("Mean net return per event, %")
    axes[1].set_title("Mean with 95 % bootstrap interval")
    axes[1].grid(axis="x", visible=False)
    fig.suptitle("Part 2 (post-hoc): selling the earnings straddle", x=0.0, ha="left", fontsize=12,
                 fontweight="bold")
    fig.tight_layout()
    _footer(fig, f"{SOURCE} Short straddle: return on premium [A13]. Iron butterfly: return on maximum loss [A14]. "
                 f"Base half-spread [A6]. Defined after seeing part 1. {period}.")
    return fig
