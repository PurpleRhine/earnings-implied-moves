"""Data access: SEC EDGAR (earnings releases), Alpaca (stock and option bars), FRED (risk-free rate).

Every raw response is cached unchanged under ``data/raw`` and reused on the next run. Credentials are read from
environment variables or a local, git-ignored ``.env`` file and never written anywhere.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import time
from pathlib import Path
from typing import Any

import pandas as pd
import requests


class DataUnavailableError(RuntimeError):
    """A required data source could not be reached or returned no usable data."""


ALPACA_HELP = """Alpaca credentials missing. Set ALPACA_API_KEY and ALPACA_SECRET_KEY (and ALPACA_PAPER=true for a
paper account) as environment variables or in a local .env file (see .env.example)."""
SEC_HELP = """SEC_USER_AGENT missing. The SEC asks automated clients to identify themselves, e.g.
SEC_USER_AGENT="Your Name your.email@example.com" in a local .env file (see .env.example)."""


def load_env_file(path: Path) -> None:
    """Read KEY=VALUE lines from a local .env file into os.environ; non-empty existing variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            key = key.strip().removeprefix("export ").strip()
            if not os.environ.get(key):                       # an empty shell variable must not hide the file
                os.environ[key] = value.strip().strip('"').strip("'")


def _cache_path(cache_dir: Path, url: str, params: dict | None) -> Path:
    digest = hashlib.sha256(json.dumps([url, params or {}], sort_keys=True).encode()).hexdigest()[:24]
    return cache_dir / f"{digest}.json"


class Http:
    """GET with caching, polite pauses and clear errors. ``refresh`` re-downloads cached responses."""

    def __init__(self, cache_dir: Path, headers: dict[str, str], timeout: float, pause: float, refresh: bool = False):
        self.cache_dir, self.headers, self.timeout, self.pause, self.refresh = cache_dir, headers, timeout, pause, refresh
        cache_dir.mkdir(parents=True, exist_ok=True)

    def get_json(self, url: str, params: dict | None = None, cache: bool = True) -> Any:
        path = _cache_path(self.cache_dir, url, params)
        if cache and path.exists() and not self.refresh:
            return json.loads(path.read_text(encoding="utf-8"))
        time.sleep(self.pause)
        try:
            response = requests.get(url, params=params, headers=self.headers, timeout=self.timeout)
        except requests.RequestException as error:
            raise DataUnavailableError(f"GET {url} failed: {error}") from error
        if response.status_code == 403:
            raise PermissionError(f"HTTP 403 for {url}: {response.text[:200]}")
        if response.status_code != 200:
            raise DataUnavailableError(f"HTTP {response.status_code} for {url}: {response.text[:200]}")
        payload = response.json()
        if cache:
            path.write_text(json.dumps(payload), encoding="utf-8")
        return payload


# --------------------------------------------------------------------------------------------------- EDGAR

def edgar_client(config: dict, root: Path, refresh: bool = False) -> Http:
    load_env_file(root / ".env")
    agent = os.environ.get("SEC_USER_AGENT", "").strip()
    if not agent:
        raise DataUnavailableError(SEC_HELP)
    data = config["data"]
    return Http(root / data["raw_dir"] / "edgar", {"User-Agent": agent}, data["request_timeout_s"],
                max(data["request_pause_s"], 0.11), refresh)


def ticker_to_cik(http: Http, config: dict) -> dict[str, int]:
    payload = http.get_json(config["data"]["sec_tickers_url"])
    return {row["ticker"].upper(): int(row["cik_str"]) for row in payload.values()}


def company_filings(http: Http, config: dict, cik: int, since: str) -> pd.DataFrame:
    """All filings of a company since ``since`` (recent block plus older submission files when needed)."""
    url = config["data"]["sec_submissions_url"].format(cik=cik)
    payload = http.get_json(url)
    blocks = [payload["filings"]["recent"]]
    for extra in payload["filings"].get("files", []):
        if extra.get("filingTo", "0000") >= since:
            blocks.append(http.get_json(f"https://data.sec.gov/submissions/{extra['name']}"))
    frames = [pd.DataFrame({k: block[k] for k in ("form", "filingDate", "acceptanceDateTime", "items")})
              for block in blocks]
    filings = pd.concat(frames, ignore_index=True)
    filings["accepted_utc"] = pd.to_datetime(filings["acceptanceDateTime"], utc=True)
    filings["filing_date"] = pd.to_datetime(filings["filingDate"]).dt.date
    return filings[filings["filingDate"] >= since].reset_index(drop=True)


# --------------------------------------------------------------------------------------------------- Alpaca

def alpaca_clients(config: dict, root: Path, refresh: bool = False) -> tuple[Http, Http, bool]:
    """(market-data client, trading-API client for contract lists, paper flag)."""
    load_env_file(root / ".env")
    key, secret = os.environ.get("ALPACA_API_KEY", ""), os.environ.get("ALPACA_SECRET_KEY", "")
    if not key or not secret:
        raise DataUnavailableError(ALPACA_HELP)
    paper = os.environ.get("ALPACA_PAPER", "true").lower() == "true"
    data = config["data"]
    headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}
    market = Http(root / data["raw_dir"] / "alpaca", headers, data["request_timeout_s"], data["request_pause_s"], refresh)
    trading = Http(root / data["raw_dir"] / "alpaca", headers, data["request_timeout_s"], data["request_pause_s"],
                   refresh)
    return market, trading, paper


def _paged(http: Http, url: str, params: dict, key: str, cache: bool = True) -> list | dict:
    results: list | dict = [] if key == "option_contracts" else {}
    token = None
    while True:
        query = dict(params, **({"page_token": token} if token else {}))
        payload = http.get_json(url, query, cache=cache)
        part = payload.get(key) or ([] if key == "option_contracts" else {})
        if isinstance(results, list):
            results.extend(part)
        else:
            for symbol, rows in part.items():
                results.setdefault(symbol, []).extend(rows)
        token = payload.get("next_page_token")
        if not token:
            return results


def bars_frame(rows: list[dict]) -> pd.DataFrame:
    """Alpaca bar list -> DataFrame indexed by bar start (UTC) with open/high/low/close/volume/trades."""
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume", "trades"])
    frame = pd.DataFrame(rows)
    frame.index = pd.to_datetime(frame["t"], utc=True)
    frame = frame.rename(columns={"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume", "n": "trades"})
    return frame[["open", "high", "low", "close", "volume", "trades"]].sort_index()


def stock_bars(http: Http, config: dict, symbol: str, start: pd.Timestamp, end: pd.Timestamp,
               timeframe: str = "1Min") -> pd.DataFrame:
    """Stock bars incl. pre- and after-market prints [A10 barrier path]; SIP feed with IEX fallback."""
    url = f"{config['data']['alpaca_data_url']}/v2/stocks/bars"
    for feed in dict.fromkeys([config["data"]["stock_feed"], "iex"]):
        params = {"symbols": symbol, "timeframe": timeframe, "start": start.isoformat(), "end": end.isoformat(),
                  "limit": 10000, "adjustment": "raw", "feed": feed, "sort": "asc"}
        try:
            return bars_frame(_paged(http, url, params, "bars").get(symbol, []))
        except PermissionError:
            continue
    raise DataUnavailableError(f"No stock bar access for {symbol} (feeds {config['data']['stock_feed']}, iex)")


def option_contracts(http: Http, config: dict, paper: bool, underlying: str, expiration_gte: str,
                     expiration_lte: str) -> pd.DataFrame:
    """Listed option contracts (active and expired) with expiry and strike."""
    base = config["data"]["alpaca_paper_url" if paper else "alpaca_live_url"]
    rows = []
    for status in ("inactive", "active"):
        params = {"underlying_symbols": underlying, "status": status, "expiration_date_gte": expiration_gte,
                  "expiration_date_lte": expiration_lte, "limit": 10000}
        rows += _paged(http, f"{base}/v2/options/contracts", params, "option_contracts")
    if not rows:
        return pd.DataFrame(columns=["symbol", "type", "strike", "expiration"])
    frame = pd.DataFrame(rows)
    return pd.DataFrame({"symbol": frame["symbol"], "type": frame["type"], "strike": frame["strike_price"].astype(float),
                         "expiration": pd.to_datetime(frame["expiration_date"]).dt.date}).drop_duplicates("symbol")


def option_bars(http: Http, config: dict, symbols: list[str], start: pd.Timestamp, end: pd.Timestamp,
                timeframe: str = "1Min") -> dict[str, pd.DataFrame]:
    """Option bars (trade-based; Alpaca offers no historical quotes) for several contracts."""
    url = f"{config['data']['alpaca_data_url']}/v1beta1/options/bars"
    params = {"symbols": ",".join(symbols), "timeframe": timeframe, "start": start.isoformat(),
              "end": end.isoformat(), "limit": 10000, "sort": "asc"}
    found = _paged(http, url, params, "bars")
    return {symbol: bars_frame(found.get(symbol, [])) for symbol in symbols}


def latest_option_quotes(http: Http, config: dict, symbols: list[str]) -> dict[str, dict]:
    """Current bid/ask (indicative feed) - used by the forward quote collector, never for history."""
    url = f"{config['data']['alpaca_data_url']}/v1beta1/options/quotes/latest"
    return http.get_json(url, {"symbols": ",".join(symbols), "feed": "indicative"}, cache=False).get("quotes", {})


def latest_stock_price(http: Http, config: dict, symbol: str) -> float:
    url = f"{config['data']['alpaca_data_url']}/v2/stocks/trades/latest"
    payload = http.get_json(url, {"symbols": symbol, "feed": "iex"}, cache=False)
    return float(payload["trades"][symbol]["p"])


# --------------------------------------------------------------------------------------------------- FRED

def risk_free_rate(config: dict, root: Path) -> pd.Series:
    """3-month T-bill rate (decimal, daily, forward-filled) for Black-Scholes [A9]."""
    path = root / config["data"]["raw_dir"] / "fred_DTB3.csv"
    if not path.exists():
        try:
            response = requests.get(config["data"]["fred_rate_url"], timeout=config["data"]["request_timeout_s"])
            response.raise_for_status()
        except requests.RequestException as error:
            raise DataUnavailableError(f"FRED download failed: {error}") from error
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(response.content)
    frame = pd.read_csv(io.BytesIO(path.read_bytes()))
    frame.columns = ["date", "rate"]
    series = pd.to_numeric(frame["rate"], errors="coerce") / 100.0
    series.index = pd.to_datetime(frame["date"])
    return series.dropna().asfreq("D").ffill()
