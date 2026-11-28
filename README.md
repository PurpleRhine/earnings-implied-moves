# Earnings Strangle Study

**Do stocks move more on earnings than their options price in, and could a trader have profited after costs?**

A reproducible historical study of quarterly earnings releases of **Tesla**, **18 biotech** and **6 large-cap pharma**
stocks since March 2024, built from free data (SEC EDGAR and Alpaca). It compares the realized price move from the
last close before an earnings release to the next morning with the move implied by the at-the-money option straddle,
then evaluates two ways to bet on a big move:

1. **Long option straddle**, priced from **observed option trades**, with transaction costs varied in a sensitivity analysis.
2. **Knock-out (turbo) strangle**, one long and one short knock-out certificate with leverage 20/50/100.
   No historical prices exist for such products, so this leg is a **transparent model** [A10].

> Historical study, not investment advice.

## Results

> **Not yet computed.** The pipeline needs Alpaca credentials and runs on a private server
> (see [docs/running_on_a_server.md](docs/running_on_a_server.md)). Tables and figures will appear in
> `results/` after the first run, and this section will summarize them.

The report answers, per group and per chronological split (development 2024-03 to 2025-06, test from 2025-07):

| Question | Output |
|---|---|
| How often did the stock move more than implied? | `summary.csv` → `share_move_above_implied`, figure 1 |
| Did a long straddle make money after costs? | `summary.csv` → mean, 95 % bootstrap interval, win rate; figures 2 and 4 |
| Up to which bid/ask spread does it still break even? | `breakeven_spreads.csv`, figure 3 |
| How does the modelled knock-out strangle compare? | same tables, `ko*` columns (MODEL A10) |
| How much does the exit time matter? | `exit_time_sensitivity.csv` |
| How strong is the post-earnings volatility crush? | figure 5 (MODEL A9) |
| **Part 2 (post-hoc):** does *selling* the straddle work, naked or with protective wings? | `short_summary.csv`, `short_breakeven_spreads.csv`, figure 7 (A13, A14) |

## What is observed and what is assumed

Every assumption has an ID, appears as `[A..]` in code, config and figure footers, and is listed with its likely
effect in the **[assumption register](docs/assumptions.md)**. The essentials:

| | Source |
|---|---|
| Announcement time | **observed**: SEC 8-K acceptance timestamp, earnings filing identified by rule A1 |
| Stock and option prices | **observed** trades (1-minute bars); last trade in 30 min stands in for the mid price (A5) |
| Bid/ask spread | **assumed** (A6): Alpaca has no historical quotes, so the spread is varied from 0 to 20 % and a break-even spread is reported |
| Implied move | straddle / stock price, a market convention (A11) |
| Implied volatility | **MODEL**: Black-Scholes, only for description (A9) |
| Knock-out strangle | **MODEL**: intrinsic pricing, barrier on every print, no financing (A10), an upper bound for real products |

## Method in one picture

```
8-K Item 2.02 (EDGAR) ─► before open / after close ─► entry 15:45 ET last session before
                                                     exit  10:00 ET first session after
                                   │
      Alpaca 1-min stock + option trades ─► realized move vs implied move
                                          ─► straddle return (costs grid)
                                          ─► knock-out strangle model (leverage, spread grid)
                                   │
                  bootstrap intervals · break-even spreads · chronological test split
```

Details: [docs/methodology.md](docs/methodology.md) · data: [docs/data_sources.md](docs/data_sources.md)

## Repository

```
config.yaml                  every parameter, tagged with its assumption ID
src/earnings_strangle/
  sources.py                 EDGAR, Alpaca, FRED clients with on-disk cache
  events.py                  earnings release detection and trade window      [A1-A4]
  products.py                prices, straddle costs, knock-out model          [A5-A8, A10]
  black_scholes.py           pricing and implied volatility                   MODEL [A9]
  backtest.py                per-event evaluation (pure, unit-tested)
  metrics.py                 bootstrap intervals, break-even spreads
  plots.py, cli.py           figures and command line
tests/                       synthetic-data tests, no network
docs/                        assumptions, methodology, data sources, how to run
results/                     derived tables and figures (no raw prices, see licensing)
```

## Reproduce

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env               # Alpaca paper keys + SEC user agent
.venv/bin/earnings-strangle all    # events -> backtest -> report
.venv/bin/pytest                   # unit tests, no credentials needed
```

## Limitations

* Short sample: option minute bars on Alpaca reach back to 2024, about 8 earnings per stock.
* No historical bid/ask: profitability is shown as a function of the spread, not as one number.
* Universe chosen with hindsight (A12); results describe these stocks, not earnings in general.
* The knock-out strangle is a model of an idealized product.
* Events are treated as independent in the confidence intervals.

## License

MIT, see [LICENSE](LICENSE). Market data belongs to its providers and is not redistributed.
