"""Command-line interface.

    earnings-strangle events          EDGAR earnings releases + trading sessions -> data/processed/events.csv
    earnings-strangle backtest        option data per event -> data/processed/event_results_full.csv
    earnings-strangle report          tables and figures in results/ from the backtest results
    earnings-strangle all             events, backtest, report
    earnings-strangle collect-quotes  forward collector: today's bid/ask of near-the-money options (run daily)

Credentials come from environment variables or a local .env file (see .env.example).
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import pandas as pd  # noqa: E402
import yaml  # noqa: E402

from . import plots, sources  # noqa: E402
from .backtest import run_backtest  # noqa: E402
from .events import earnings_releases, event_table  # noqa: E402
from .metrics import (  # noqa: E402
    assign_split,
    breakeven_table,
    mean_iron_fly_return,
    mean_ko_return,
    mean_short_straddle_return,
    mean_straddle_return,
    short_breakeven_table,
    short_strategy_columns,
    summarize,
    summarize_returns,
)
from .products import local_time, select_straddle, session_dates  # noqa: E402

# Columns with raw market prices stay local (Alpaca terms); the committed table holds derived values only.
RAW_PRICE_COLUMNS = ["spot_entry", "spot_exit", "call_entry", "put_entry", "call_exit", "put_exit", "straddle_entry",
                     "strike", "call_symbol", "put_symbol", "spot_entry_time", "wing_call_entry", "wing_put_entry",
                     "wing_call_exit", "wing_put_exit", "wing_call_strike", "wing_put_strike", "wing_call_symbol",
                     "wing_put_symbol"]


def load_config(path: Path) -> dict:
    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def _universe(config: dict) -> list[tuple[str, str]]:
    return [(ticker, group) for group, tickers in config["universe"].items() for ticker in tickers]


def _git_state(root: Path) -> dict:
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True,
                                check=True).stdout.strip()
        changed = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no", "--", "src", "config.yaml"],
                                 cwd=root, capture_output=True, text=True, check=True).stdout.strip()
        return {"git_commit": commit, "git_source_modified": bool(changed)}
    except (OSError, subprocess.CalledProcessError):
        return {"git_commit": None, "git_source_modified": None}


def command_events(config: dict, root: Path, refresh: bool) -> pd.DataFrame:
    edgar = sources.edgar_client(config, root, refresh)
    market, _, _ = sources.alpaca_clients(config, root, refresh)
    ciks = sources.ticker_to_cik(edgar, config)
    tz = config["trade"]["timezone"]
    start, end = config["period"]["start"], config["period"]["end"]
    first = (pd.Timestamp(start) - pd.Timedelta(days=10)).tz_localize("UTC")
    last = pd.Timestamp(end).tz_localize("UTC") if end else pd.Timestamp.now(tz="UTC").normalize()
    frames = []
    for ticker, group in _universe(config):
        if ticker not in ciks:
            print(f"[warn] {ticker}: no CIK at the SEC (foreign filer?) - skipped")
            continue
        filings = sources.company_filings(edgar, config, ciks[ticker], str(first.date() - pd.Timedelta(days=60)))
        releases = earnings_releases(filings, config["events"]["max_days_before_periodic_report"])
        daily = sources.stock_bars(market, config, ticker, first, last + pd.Timedelta(days=10), "1Day")
        frames.append(event_table(releases, ticker, group, session_dates(daily, tz), config, start, end))
        print(f"events: {ticker:5s} {len(frames[-1])} earnings releases")
    events = pd.concat(frames, ignore_index=True)
    out = root / config["data"]["processed_dir"]
    out.mkdir(parents=True, exist_ok=True)
    events.to_csv(out / "events.csv", index=False)
    check = events[events["ticker"] == "TSLA"][["accepted_local", "timing", "entry_session", "exit_session", "status"]]
    print("\nCheck the timing on a known company (TSLA reports after the close, about 16:05 New York time):")
    print(check.to_string(index=False))
    print(f"\n{(events['status'] == 'ok').sum()} of {len(events)} events usable; saved to {out / 'events.csv'}")
    return events


def command_backtest(config: dict, root: Path, refresh: bool) -> pd.DataFrame:
    path = root / config["data"]["processed_dir"] / "events.csv"
    if not path.exists():
        raise sources.DataUnavailableError("events.csv missing - run 'earnings-strangle events' first")
    events = pd.read_csv(path, parse_dates=["accepted_utc"])
    for column in ("entry_session", "exit_session"):
        events[column] = pd.to_datetime(events[column]).dt.date
    results = run_backtest(events, config, root, refresh)
    out = root / config["data"]["processed_dir"] / "event_results_full.csv"
    results.to_csv(out, index=False)
    print(f"backtest: {(results['status'] == 'ok').sum()} evaluated, {(results['status'] != 'ok').sum()} excluded")
    return results


def command_report(config: dict, root: Path) -> None:
    full = pd.read_csv(root / config["data"]["processed_dir"] / "event_results_full.csv",
                       parse_dates=["accepted_utc"])
    tables = root / config["output"]["tables_dir"]
    figures = root / config["output"]["figures_dir"]
    tables.mkdir(parents=True, exist_ok=True)
    dpi = config["output"]["dpi"]
    exclusions = full[full["status"] != "ok"].groupby("status").size().rename("events")
    exclusions.to_csv(tables / "excluded_events_by_reason.csv")
    results = full[full["status"] == "ok"].copy()
    if results.empty:
        raise sources.DataUnavailableError("No evaluated event - nothing to report")
    for column in ("entry_session", "exit_session"):
        results[column] = pd.to_datetime(results[column]).dt.date
    for column in [c for c in results.columns if c.endswith(("_long_out", "_short_out"))]:
        results[column] = results[column].astype(str).str.lower().eq("true")
    results["split"] = assign_split(pd.Series(results["entry_session"].astype(str), index=results.index),
                                    config["period"]["splits"])
    results.drop(columns=[c for c in RAW_PRICE_COLUMNS if c in results.columns]).to_csv(
        tables / "event_results.csv", index=False, float_format="%.5f")

    summaries = pd.concat([summarize(results, config, ["group", "split"]).assign(level="group x split"),
                           summarize(results, config, ["group"]).assign(split="all", level="group"),
                           summarize(results, config, []).assign(group="all", split="all", level="all")],
                          ignore_index=True)
    summaries.to_csv(tables / "summary.csv", index=False, float_format="%.5f")
    breakeven = pd.concat([breakeven_table(results, config, ["group"]),
                           breakeven_table(results, config, []).assign(group="all")], ignore_index=True)
    breakeven.to_csv(tables / "breakeven_spreads.csv", index=False, float_format="%.4f")
    exit_cols = [c for c in results.columns if c.startswith("straddle_net_exit_")]
    results[exit_cols].mean().rename("mean_net_return").to_csv(tables / "exit_time_sensitivity.csv")
    short, medium = config["trade"]["expiry_buckets"]                    # [A8] longer expiries carry time value
    results["expiry_bucket"] = pd.cut(results["days_to_expiry"], [-1, short, medium, 10_000],
                                      labels=[f"<={short}d", f"{short + 1}-{medium}d", f">{medium}d"]).astype(str)
    summarize(results, config, ["expiry_bucket"]).to_csv(tables / "summary_by_expiry.csv", index=False,
                                                         float_format="%.5f")

    grid = sorted(set(config["costs"]["option_half_spread_grid"]) | set(config["knockout"]["half_spread_grid"]))
    curves = pd.DataFrame({"straddle": [mean_straddle_return(results, h, config) for h in grid],
                           **{f"ko{lev}": [mean_ko_return(results, lev, h) for h in grid]
                              for lev in config["knockout"]["leverages"]}}, index=grid)
    curves.index.name = "half_spread_pct"
    curves.to_csv(tables / "cost_curves.csv", float_format="%.5f")
    _report_short_volatility(config, results, tables, figures, dpi)

    period = f"Events {results['entry_session'].min()} to {results['entry_session'].max()}, n={len(results)}"
    h, ko = config["costs"]["option_half_spread_pct"], config["knockout"]
    plots.save(plots.plot_realized_vs_implied(results, period), figures / "01_realized_vs_implied.png", dpi)
    plots.save(plots.plot_return_distributions(
        results, f"straddle_net_h{h:g}", f"ko{ko['base_leverage']}_net_h{ko['half_spread_pct']:g}",
        (f"Option straddle, half-spread {h:g} % [A6]",
         f"Knock-out strangle, leverage {ko['base_leverage']}, half-spread {ko['half_spread_pct']:g} % [A10]"),
        period), figures / "02_return_distributions.png", dpi)
    plots.save(plots.plot_cost_breakeven(curves, period), figures / "03_cost_breakeven.png", dpi)
    plots.save(plots.plot_by_group(summaries[summaries["level"] == "group x split"].reset_index(drop=True), period),
               figures / "04_by_group.png", dpi)
    plots.save(plots.plot_iv_crush(results, period), figures / "05_iv_crush_model.png", dpi)
    _example_figure(config, root, full, figures, dpi)

    metadata = {"run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), **_git_state(root),
                "python": platform.python_version(), "pandas": pd.__version__, "config": config,
                "events_total": int(len(full)), "events_evaluated": int(len(results))}
    (tables / "run_metadata.json").write_text(json.dumps(metadata, indent=2, default=str), encoding="utf-8")
    print(f"report: {len(results)} events; tables in {tables}, figures in {figures}")


def _report_short_volatility(config: dict, results: pd.DataFrame, tables: Path, figures: Path, dpi: int) -> None:
    """PART 2, POST-HOC [A13, A14]: tables short_*.csv and figure 07."""
    columns = short_strategy_columns(config)
    summary = pd.concat([summarize_returns(results, columns, config, ["group", "split"]).assign(level="group x split"),
                         summarize_returns(results, columns, config, ["group"]).assign(split="all", level="group"),
                         summarize_returns(results, columns, config, ["split"]).assign(group="all", level="split"),
                         summarize_returns(results, columns, config, []).assign(group="all", split="all",
                                                                                level="all")],
                        ignore_index=True)
    summary.to_csv(tables / "short_summary.csv", index=False, float_format="%.5f")
    pd.concat([short_breakeven_table(results, config, ["group"]),
               short_breakeven_table(results, config, []).assign(group="all")], ignore_index=True).to_csv(
        tables / "short_breakeven_spreads.csv", index=False, float_format="%.4f")
    coverage = results["iron_fly_status"].value_counts()
    if "iron_fly_exit_capped" in results:
        coverage["ok, exit value capped at wing width [A14]"] = int(
            results["iron_fly_exit_capped"].astype(str).str.lower().eq("true").sum())
    coverage.rename("events").to_csv(tables / "short_iron_fly_coverage.csv")
    grid = config["costs"]["option_half_spread_grid"]
    pd.DataFrame({"short_straddle_exit_1000": [mean_short_straddle_return(results, h, config) for h in grid],
                  "iron_fly_exit_1000": [mean_iron_fly_return(results, h, config) for h in grid]},
                 index=pd.Index(grid, name="half_spread_pct")).to_csv(tables / "short_cost_curves.csv",
                                                                     float_format="%.5f")
    period = f"Events {results['entry_session'].min()} to {results['entry_session'].max()}, n={len(results)}"
    plots.save(plots.plot_short_strategies(results, columns, summary[summary["level"] == "split"], period),
               figures / "07_short_strategies.png", dpi)


def _example_figure(config: dict, root: Path, full: pd.DataFrame, figures: Path, dpi: int) -> None:
    """Most recent evaluated Tesla event (cached data, no new download)."""
    tesla = full[(full["ticker"] == "TSLA") & (full["status"] == "ok")]
    if tesla.empty:
        return
    event = tesla.sort_values("accepted_utc").iloc[-1].copy()
    for column in ("entry_session", "exit_session"):
        event[column] = pd.Timestamp(event[column]).date()
    market, _, _ = sources.alpaca_clients(config, root)
    tz = config["trade"]["timezone"]
    stock = sources.stock_bars(market, config, "TSLA", local_time(event["entry_session"], "04:00", tz),
                               local_time(event["exit_session"], "20:00", tz))
    entry_ts = local_time(event["entry_session"], config["trade"]["entry_time"], tz)
    exit_ts = local_time(event["exit_session"], config["trade"]["exit_time"], tz)
    path = stock[(stock.index >= entry_ts - pd.Timedelta(minutes=30)) & (stock.index <= exit_ts)]
    plots.save(plots.plot_example_event(event, path, config["knockout"]["base_leverage"], tz),
               figures / "06_example_event_tsla.png", dpi)


def command_collect_quotes(config: dict, root: Path) -> None:
    """Store today's indicative bid/ask of the near-the-money straddle for every stock (append-only CSV).

    Historical quotes are not available from Alpaca; running this daily builds a record of real spreads that can
    later replace assumption [A6] for future events. Read-only: no orders are placed.
    """
    market, trading, paper = sources.alpaca_clients(config, root)
    today = pd.Timestamp.now(tz=config["trade"]["timezone"]).date()
    rows = []
    for ticker, group in _universe(config):
        try:
            spot = sources.latest_stock_price(market, config, ticker)
            contracts = sources.option_contracts(trading, config, paper, ticker, str(today),
                                                 str(today + pd.Timedelta(days=config["trade"]["max_days_to_expiry"])))
            chosen = select_straddle(contracts, spot, today)
            if chosen is None:
                continue
            quotes = sources.latest_option_quotes(market, config, [chosen[0]["symbol"], chosen[1]["symbol"]])
            for leg in chosen:
                quote = quotes.get(leg["symbol"], {})
                rows.append({"collected_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "ticker": ticker, "group": group, "spot": spot, "symbol": leg["symbol"],
                             "type": leg["type"], "strike": leg["strike"], "expiration": leg["expiration"],
                             "bid": quote.get("bp"), "ask": quote.get("ap"), "quote_time": quote.get("t"),
                             "feed": "indicative"})
        except (sources.DataUnavailableError, PermissionError, KeyError) as error:
            print(f"[warn] {ticker}: {error}")
    out = root / "data" / "collected" / f"quotes_{today:%Y-%m}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out, mode="a", header=not out.exists(), index=False)
    print(f"collect-quotes: {len(rows)} quotes appended to {out}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="earnings-strangle", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["events", "backtest", "report", "all", "collect-quotes"])
    parser.add_argument("--config", default="config.yaml", type=Path)
    parser.add_argument("--root", default=".", type=Path)
    parser.add_argument("--refresh", action="store_true", help="download again instead of using cached responses")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    config = load_config(root / args.config if not args.config.is_absolute() else args.config)
    try:
        if args.command in ("events", "all"):
            command_events(config, root, args.refresh)
        if args.command in ("backtest", "all"):
            command_backtest(config, root, args.refresh)
        if args.command in ("report", "all"):
            command_report(config, root)
        if args.command == "collect-quotes":
            command_collect_quotes(config, root)
    except sources.DataUnavailableError as error:
        print(f"\nERROR: {error}", file=sys.stderr)
        return 2
    except PermissionError as error:
        hint = ("The SEC rejects requests without a real contact in SEC_USER_AGENT (\"Name name@domain.com\")."
                if "sec.gov" in str(error) else "Check the Alpaca keys and ALPACA_PAPER in .env.")
        print(f"\nERROR: access denied ({str(error).split(': ', 1)[0]}). {hint}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
