# Earnings Strangle Study

[![CI](https://github.com/PurpleRhine/earnings-strangle-study/actions/workflows/ci.yml/badge.svg)](https://github.com/PurpleRhine/earnings-strangle-study/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

Do stocks move more on earnings than their options price in, and could a trader have profited after costs?

This is a reproducible historical study of 164 quarterly earnings releases of Tesla, 18 biotech and 6 large-cap
pharma stocks (April 2024 to November 2026), built entirely from free data: SEC EDGAR for the exact announcement time
and Alpaca for 1-minute stock and option trades. It compares the realized move from the last session before the
release to the next morning with the move implied by the at-the-money straddle, and tests four ways to trade it:

| | Strategy | Prices |
|---|---|---|
| Part 1 | Long straddle: bet on a big move | observed option trades, costs as a sensitivity grid |
| Part 1 | Knock-out (turbo) strangle, leverage 20/50/100: the original idea behind the study | MODEL [A10], no product prices exist |
| Part 2 | Short straddle and iron butterfly: bet on a small move | observed option trades; designed after part 1 (post-hoc) |

In short, the options priced earnings moves about right on average, and neither buying nor selling them earned money
after realistic costs:

* The options overestimated the typical move (median 5.4 % implied vs. 3.6 % realized), but rare large surprises made
  them roughly fair on average.
* Buying the straddle lost 4.2 % per event after realistic costs, selling it 7.3 %.
* The knock-out strangle earns +33 % per event in the model, with a median of -100 %. The gain is the overnight gap
  risk that the model leaves unpriced, which a real issuer would charge as a premium.
* Every assumption has an ID (A1 to A14) that appears in the code, the config and the figure footers. Costs that
  cannot be observed are reported as break-even spreads.

> Historical study, not investment advice.

## Results

The sample has 164 earnings events between April 2024 and November 2026 (Tesla 11, biotech 89, pharma 64), each with
an observed option trade within 30 minutes before entry and exit. The results come from a run at commit `55e4288`,
see [`results/tables/run_metadata.json`](results/tables/run_metadata.json).

![Realized vs implied move](results/figures/01_realized_vs_implied.png)

### 1. The options overestimated the typical move

| Group | Events | Median realized move | Median implied move | Moved more than implied |
|---|---|---|---|---|
| Tesla | 11 | 4.0 % | 7.2 % | 45 % |
| Biotech | 89 | 4.5 % | 7.1 % | 30 % |
| Pharma | 64 | 2.9 % | 4.5 % | 38 % |
| All | 164 | 3.6 % | 5.4 % | 34 % |

In two thirds of the events the stock moved less than the straddle implied, and implied volatility fell after the
release in 79 % of events (figure 5, MODEL A9). The few large surprises were large enough that the average straddle
still broke even before costs.

### 2. Buying the straddle: no edge after costs

| | Mean per event | 95 % interval | Median | Win rate |
|---|---|---|---|---|
| Before costs (traded prices) | +1.4 % | | | |
| After costs, half-spread 2.5 % [A6] | -4.2 % | -11.1 % to +3.0 % | -16.0 % | 38 % |
| Test period only (from July 2025), by group | -5.9 % to -11.6 % | | | |

No spread is low enough to break even across all events: commissions and the one-cent minimum spread alone push the
mean below zero. Exiting at 10:30 instead of 10:00 helps slightly (-3.4 %), and holding until 15:45 hurts (-11.8 %)
because the volatility crush continues during the day
([`exit_time_sensitivity.csv`](results/tables/exit_time_sensitivity.csv)).

![Cost sensitivity](results/figures/03_cost_breakeven.png)

### 3. Knock-out strangle: positive in the model, because the model leaves out gap risk (MODEL A10)

At leverage 100 and a 1 % half-spread the model earns +33 % per event on average and stays positive up to
half-spreads of about 15 %. The median, however, is -100 %: in 63 % of events both legs are knocked out. The mean
comes from a few overnight gaps in which the surviving leg pays its full intrinsic value, many times the stake. Real
issuers price this gap risk through premiums, wider spreads before earnings or trading halts, and the model leaves
all of these out by design. The break-even spread is therefore the gap-risk premium an issuer would need to charge,
and not a profit anyone could earn. Tesla shows how much of a lottery this is: +331 % in the 5 development events and
-100 % in all 6 test events.

![Return distributions](results/figures/02_return_distributions.png)

### 4. Part 2 (post-hoc): selling the straddle does not work either

Part 1 showed that typical moves were overpriced, so part 2 tests the reverse trade, with rules fixed before its
first run [A13, A14]. It was designed after seeing all part-1 results, so it is a hypothesis and not an
out-of-sample test.

| Strategy (half-spread 2.5 %) | Events | Mean | 95 % interval | Median | Win rate |
|---|---|---|---|---|---|
| Short straddle, exit 10:00 (return on premium) | 164 | -7.3 % | -15.3 % to +0.3 % | +4.2 % | 54 % |
| Short straddle, exit 15:45 | 79 | +0.7 % | -14.8 % to +14.5 % | +23.3 % | 65 % |
| Iron butterfly, exit 10:00 (return on max. loss) | 130 | -17.4 % | -26.7 % to -8.1 % | -17.7 % | 43 % |
| Iron butterfly, exit 15:45 | 46 | -8.8 % | -25.4 % to +7.2 % | +1.7 % | 52 % |

The seller wins most of the time and still loses on average, because the worst 5 % of events cost more than the
whole premium (worst: -253 %). Both strategies are negative even without spreads (-2.9 % and -6.3 %), so no
break-even spread exists. The protective wings make it worse, because four legs pay four spreads. The 15:45 exits
look better, but they only cover events whose options traded shortly before 15:45, a more liquid subset, so they
cannot be compared directly. Biotech with a 15:45 exit shows +14 % on 25 events; with 24 strategy x group x period
cells, one such cell is expected by chance, and its interval includes zero.

![Short strategies](results/figures/07_short_strategies.png)

### Interpretation

Around earnings these options were priced close to fair. Sellers collect a premium that the rare large move takes
back, and buyers pay for protection that pays off just often enough. What remains is the bid/ask spread, which goes
to whoever provides liquidity. The study shows this with observed prices, makes every assumption explicit and turns
the unobserved cost into a break-even number.

All tables: [`results/tables/`](results/tables/) · all figures: [`results/figures/`](results/figures/)

## What is observed and what is assumed

Every assumption has an ID, appears as `[A..]` in the code, the config and the figure footers, and is listed with
its likely effect in the [assumption register](docs/assumptions.md). The most important ones:

| | Source |
|---|---|
| Announcement time | observed: SEC 8-K acceptance timestamp, earnings filing identified by rule A1 |
| Stock and option prices | observed trades (1-minute bars); the last trade in 30 min stands in for the mid price (A5) |
| Bid/ask spread | assumed (A6): Alpaca has no historical quotes, so the spread is varied from 0 to 20 % and a break-even spread is reported |
| Implied move | straddle / stock price, a market convention (A11) |
| Implied volatility | MODEL: Black-Scholes, only for description (A9) |
| Knock-out strangle | MODEL: intrinsic pricing, barrier on every print, no financing (A10), an upper bound for real products |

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

## Methods used

* Event study with point-in-time data: announcement times from regulatory filings, time zones and daylight saving
  time, entry strictly before the news, and a chronological development/test split.
* Market data with gaps: without historical quotes, the study uses last trades with explicit liquidity filters and
  turns costs into a break-even question. Every exclusion is counted and explained.
* Option pricing: implied moves, Black-Scholes implied volatility and the volatility crush after earnings, and the
  payoffs of straddles, butterflies and knock-out products.
* Statistics: bootstrap intervals, medians next to means for skewed payoffs, an explicitly post-hoc part 2, and a
  warning against reading one positive cell out of many as a strategy.
* Engineering: a small Python package with 45 unit tests on synthetic data, CI with ruff and pytest, cached API
  access and config-driven parameters. The repository holds no credentials and no licensed raw data.

## Limitations

* The sample is short: option minute bars on Alpaca reach back to 2024, and 164 of 261 usable events have option
  trades near entry and exit. 97 were excluded as illiquid, mostly small biotechs with monthly options only, so the
  sample leans towards liquid names.
* 6 of the 11 Ionis (IONS) earnings 8-Ks were accepted during trading hours and are excluded (A3). If the press
  release went out before the open, the filing time misclassifies them (A2); this was not checked by hand.
* Last trades of different legs are not simultaneous (A5). For 5 iron butterflies this implied a closing cost above
  the wing width, which is capped (A14).
* There is no historical bid/ask, so profitability is shown as a function of the spread and not as one number.
* The universe was chosen with hindsight (A12); the results describe these stocks, not earnings in general.
* The knock-out strangle is a model of an idealized product.
* The confidence intervals treat events as independent.

## License

MIT, see [LICENSE](LICENSE). Market data belong to their providers and are not redistributed.

## How this project was built

Built with AI coding assistance (Claude Code). The research questions, the design decisions and the interpretation of the results are my own. I have reviewed all of the code and the results, and I can explain every part of them.
