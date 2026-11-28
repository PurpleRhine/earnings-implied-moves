# Methodology

## Question

Around quarterly earnings, did Tesla, biotech and large-cap pharma stocks move **more than their options priced in**?
If so, a long straddle bought before and sold after the release should have made money. And how does a
*modelled* knock-out (turbo) strangle, the original product idea behind this study, compare?

## Pipeline

```
SEC EDGAR 8-K Item 2.02 + 10-Q/10-K ──► events.csv          (A1-A4)
             │
Alpaca daily bars (trading sessions) ─┘
             ▼
per event: Alpaca 1-minute stock bars (04:00-20:00 ET), option contract list, 1-minute option bars
             ▼
evaluate_event                                       (pure function, unit-tested)
  spot at entry / exit                 OBSERVED + A5
  straddle choice                      A8
  implied move = straddle / spot       A11
  straddle return with costs           A6, A7 (grid)
  implied volatilities                 MODEL A9
  knock-out strangle                   MODEL A10 (L = 20, 50, 100; spread grid)
             ▼
report: summaries by group x split, bootstrap intervals, break-even spreads, figures
```

## Timing

| Release time (New York) | Entry | Exit |
|---|---|---|
| after the close (>= 16:00), e.g. Tesla | 15:45 on the release day | 10:00 next session |
| before the open (< 09:30), e.g. most pharma | 15:45 previous session | 10:00 on the release day |
| during the session | excluded (A3) | |

Trading sessions come from the stock's own daily bars, so holidays need no calendar. Times are converted with the
`America/New_York` zone (daylight saving time is tested).

## Returns

* **Straddle**: `received / paid - 1` per event, paid = (call + put) x (1 + h) x 100 + commissions,
  received = (call + put at exit) x (1 - h) x 100 - commissions (per leg, minimum 1 cent half-spread).
* **Knock-out strangle (MODEL)**: entry value of each leg = S/L; at exit the long is worth S_exit - K_long
  and the short K_short - S_exit unless the barrier was touched. Net = gross value x (1 - h) / (1 + h) - 1.
* Each event is one equal-sized bet. Means, medians, win rates and the share of events with
  realized move > implied move are reported per group and per chronological split.

## Part 2 (post-hoc): selling the straddle

Because the options overpriced the typical move, part 2 sells instead of buys: a naked short straddle [A13] and an
iron butterfly with protective wings one implied move away [A14], both from observed trades, both with the same
cost assumption, at two exits (10:00 and 15:45 on the first session after the release). The cumulative return
in date order (figure 7) shows the tail risk that an average hides: many small gains, few large losses.
This part was designed after seeing all part-1 results, so it is a hypothesis to be checked on future quarters.

## Statistics

* 95 % confidence intervals by bootstrapping events (5,000 resamples, fixed seed). This treats events as independent;
  several reports in the same week can share a market shock, so the intervals are, if anything, too narrow.
* **Break-even half-spread**: the largest h at which the mean net return is still >= 0, found by bisection.
  This turns the unknown cost into the answer: "the strategy works only if you can trade at spreads below x %".
* Multiple testing: three groups, two strategies, several leverages and exit times are reported. Any single
  positive cell should be read in that light; the test split is the check.

## Limitations

* Option history on Alpaca begins in February 2024 and minute bars of expired contracts only from about
  August 2024. 261 events had a usable announcement time, 164 had option trades near entry and exit.
* No historical bid/ask (A5, A6). The forward quote collector (`collect-quotes`) records real spreads from now on.
* The knock-out strangle is a model (A10); real products would do worse.
* American options are valued as European for the implied volatility only (A9).
