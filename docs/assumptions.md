# Assumption register

Every number in this study comes from one of three kinds of source. The tags are used throughout the code
(`[A..]` comments), in `config.yaml` and in every figure footer, so each result can be traced back to its assumptions.

| Kind | Meaning |
|---|---|
| **OBSERVED** | Taken directly from a data source: SEC filing timestamps, traded stock and option prices (Alpaca). |
| **ASSUMPTION** | A choice we had to make because the data does not tell us. Varied in a sensitivity analysis where possible. |
| **MODEL** | Computed by us with a pricing model (Black-Scholes) or a product model (knock-out). Not observed anywhere. |

The core answer of the study, *realized move vs implied move* and the *straddle return before costs*, uses only
OBSERVED inputs plus the timing rules A1 to A5. Costs (A6, A7) are assumptions. Everything about the
knock-out strangle (A10) and all implied volatilities (A9) are model output.

| ID | Kind | Assumption | Why | Likely effect | Varied? |
|---|---|---|---|---|---|
| A1 | ASSUMPTION | The earnings release is the **last 8-K with Item 2.02 within 45 days before a 10-Q/10-K**. | Item 2.02 is also used for delivery figures (Tesla) and preliminary numbers. | A wrong match would put the trade around a non-earnings date. Checked by hand on Tesla (`events` prints the list). | No, checked by inspection |
| A2 | OBSERVED / ASSUMPTION | The EDGAR **acceptance timestamp** is the announcement time. | Press releases often go out minutes before the filing; we only need before open / after close. | A release at 15:58 with a filing at 16:03 would be misclassified. Rare. | No |
| A3 | ASSUMPTION | Before 09:30 ET = before open, from 16:00 ET = after close; **intraday releases are excluded**. | No clean "before" price exists for them. | Fewer events; excluded count is reported (`excluded_events_by_reason.csv`). | No |
| A4 | ASSUMPTION | **Entry 15:45 ET** on the last session before the release, **exit 10:00 ET** on the first session after. | Entry late enough to keep time decay small, early enough for liquid options; exit after the opening auction noise. | Exit time matters for the result. | Yes: exit at 09:45, 10:00, 10:30, 15:45 (`exit_time_sensitivity.csv`) |
| A5 | ASSUMPTION | The price of a stock or option at time T is the **last trade in the 30 minutes before T** (1-minute bar close). | Alpaca has no historical bid/ask quotes, only trades. | A trade at the ask overstates the entry price, one at the bid understates it; a stale trade can be minutes old. Events without a trade in the window are excluded as illiquid. | Lookback is a parameter |
| A6 | ASSUMPTION | Buying an option costs **price x (1 + h)**, selling gives **price x (1 - h)**, at least 1 cent per option. Base case h = 2.5 %. | The real bid/ask spread is not observed historically. | The decisive unknown for profitability. | Yes: h in {0, 1, 2.5, 5, 10, 20} % and break-even h by bisection |
| A7 | ASSUMPTION | **Commission 0.65 USD per contract and side**. | Typical retail options commission at US brokers. | Small for liquid names. | No |
| A8 | ASSUMPTION | Straddle = call + put with the **nearest expiry on or after the exit session** and the **strike closest to the stock price at entry**. | Shortest option that still covers the event carries the least time value. Expiries up to 45 days after the exit are searched, because stocks without weekly options only have monthly expiries. | Strike is rarely exactly at the money; the straddle is then slightly directional. Monthly expiries carry more time value, which raises the implied move (A11) and dampens the straddle's reaction. | Results by days to expiry (`summary_by_expiry.csv`) |
| A9 | **MODEL** | **Black-Scholes** (European, no dividends, T-bill rate) to turn option prices into implied volatilities. | Alpaca provides no implied volatility for history. | Used **only for description** (figure 5, "volatility crush"). No profit-and-loss number depends on it. | No |
| A10 | **MODEL** | **Knock-out strangle**: one long and one short knock-out (turbo) with leverage L, equal money, strike = barrier at S(1 -/+ 1/L), priced at intrinsic value, worthless when the barrier is touched (no residual value), barrier observed on every 1-minute high/low including pre- and after-market, values in USD, no financing cost, no issuer premium in the base case. | No historical prices of such products exist in any free source; the model shows what the idea *would* have done under clean product terms. | Real products carry spreads, premiums and overnight financing, and some issuers do not monitor barriers outside the home exchange hours. The model is therefore an upper bound for the product idea. | Yes: L in {20, 50, 100}, spread grid, premium and regular-hours barrier as parameters |
| A11 | ASSUMPTION (convention) | **Implied move = ATM straddle price / stock price**. | Market convention; under Black-Scholes it equals the expected absolute move sqrt(2/pi) sigma sqrt(T) almost exactly (tested). | Includes the small remaining time value until expiry, so it slightly overstates the move priced for the event alone. | No |
| A12 | ASSUMPTION (selection) | **Universe chosen with hindsight**: Tesla, biotech names "known to move on earnings", large-cap pharma as contrast. | A practical, explainable universe. | Selection bias towards big movers. Results are about these stocks, not about "earnings in general". | Groups are reported separately |

## Part 2 (post-hoc): selling the straddle

Part 1 showed that the options priced a larger move than the stocks delivered in about two thirds of the events.
Part 2 tests the obvious reverse trade. **It was defined after seeing part 1, including its test period**, so its
results are a hypothesis for future quarters, not an out-of-sample confirmation. The rules below were fixed before
the first part-2 run and are not tuned afterwards.

| ID | Kind | Assumption | Why | Likely effect | Varied? |
|---|---|---|---|---|---|
| A13 | ASSUMPTION | **Short straddle**: sell the same call and put as in part 1 at entry (price x (1 - h)), buy them back at exit (price x (1 + h)). Return = P&L / premium received. | The simplest way to sell the implied move. | Loss is unlimited; margin, early assignment and borrowing limits are ignored, so the return on actual capital would be smaller and the tail risk is understated. | Exit 10:00 and 15:45; spread grid and break-even spread |
| A14 | ASSUMPTION | **Iron butterfly**: the short straddle plus a long call and a long put of the same expiry, at the first listed strikes at least one implied move (straddle price) away. Return = P&L / maximum loss (widest wing x 100 minus the net credit). | Caps the loss that makes the naked short straddle unbearable. | Four legs pay four spreads; wings are often illiquid, so fewer events. Exit commissions are not included in the maximum loss. Last trades of four legs at different moments can imply a closing cost above the wing width, which no one could trade at; the closing cost is then capped at the wing width (count in `short_iron_fly_coverage.csv`). | Wing distance is a parameter; same exits and spread grid as A13 |

## What is deliberately *not* assumed


* No Claude, no forecasting, no parameter tuning on the test period. The chronological split
  (development until 2025-06-30, test from 2025-07-01) exists so that later variations can be judged honestly.
* No synthetic option prices for the straddle: if no trade exists, the event is excluded and counted.
* Raw Alpaca prices are not committed; only derived per-event ratios and returns are.
