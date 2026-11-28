# Data sources

| Source | What | Access | Stored |
|---|---|---|---|
| SEC EDGAR submissions API (`data.sec.gov`) | 8-K, 10-Q, 10-K list with items and acceptance timestamp (UTC) | free, needs `SEC_USER_AGENT` | `data/raw/edgar/` (cache) |
| SEC `company_tickers.json` | ticker -> CIK | free | cache |
| Alpaca market data `v2/stocks/bars` | 1-minute and daily stock bars, SIP feed (falls back to IEX) | free paper account | `data/raw/alpaca/` (cache, not committed) |
| Alpaca trading API `v2/options/contracts` | active and expired option contracts | free paper account | cache |
| Alpaca `v1beta1/options/bars` | 1-minute option trade bars | free paper account | cache |
| Alpaca `v1beta1/options/quotes/latest` (indicative) | current bid/ask, only for the forward collector | free | `data/collected/` |
| FRED `DTB3` | 3-month T-bill rate for Black-Scholes | free | `data/raw/fred_DTB3.csv` |

## Checked limits of the Alpaca data (run on the author's server)

* OPRA feed: HTTP 403 on a free account; the indicative feed works.
* Expired contracts are listed from February 2024 onwards. A first spot check found no minute bars for one early
  contract before August 2024, but the full run evaluated events from April 2024, so coverage varies by contract.
* Historical option quotes: not available (404). Option snapshots carry no implied volatility.

Hence: prices are last trades (A5), spreads are assumptions (A6) and implied volatility is computed (A9).

## Licensing

Alpaca market data may not be redistributed. The repository therefore commits only derived per-event values
(moves, ratios, returns, model volatilities) and no raw prices. Anyone with a free Alpaca account can rebuild
the full data set with `earnings-strangle all`.
