"""MODEL [A9]: Black-Scholes prices and implied volatilities.

Used only to *describe* option prices (implied volatility before and after earnings, the "volatility crush").
The straddle profit and loss is computed from traded option prices, never from model prices.

Simplifications, all part of [A9]:
* European exercise. Listed US equity options are American; for the short-dated, near-the-money contracts used
  here the early-exercise premium is small, but it is not zero (puts, dividend payers).
* Dividend yield ``q`` from config (0 by default); risk-free rate = 3-month T-bill (continuous approximation).
* Time to expiry in calendar days / 365 up to 16:00 New York time on the expiration date.
"""

from __future__ import annotations

import math

from scipy.optimize import brentq
from scipy.stats import norm


def bs_price(spot: float, strike: float, years: float, rate: float, vol: float, kind: str, q: float = 0.0) -> float:
    """Black-Scholes price of a European call or put [MODEL A9]."""
    if years <= 0 or vol <= 0:
        intrinsic = spot - strike if kind == "call" else strike - spot
        return max(intrinsic, 0.0)
    sqrt_t = math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate - q + 0.5 * vol * vol) * years) / (vol * sqrt_t)
    d2 = d1 - vol * sqrt_t
    if kind == "call":
        return spot * math.exp(-q * years) * norm.cdf(d1) - strike * math.exp(-rate * years) * norm.cdf(d2)
    if kind == "put":
        return strike * math.exp(-rate * years) * norm.cdf(-d2) - spot * math.exp(-q * years) * norm.cdf(-d1)
    raise ValueError(f"kind must be 'call' or 'put', got {kind!r}")


def implied_vol(price: float, spot: float, strike: float, years: float, rate: float, kind: str,
                q: float = 0.0) -> float:
    """Volatility that reproduces ``price`` [MODEL A9]; NaN if the price is outside the no-arbitrage range."""
    if not all(map(math.isfinite, (price, spot, strike, years, rate))) or years <= 0 or price <= 0:
        return float("nan")
    low, high = 1e-4, 10.0
    try:
        f_low = bs_price(spot, strike, years, rate, low, kind, q) - price
        f_high = bs_price(spot, strike, years, rate, high, kind, q) - price
        if f_low > 0 or f_high < 0:
            return float("nan")
        return float(brentq(lambda v: bs_price(spot, strike, years, rate, v, kind, q) - price, low, high,
                            xtol=1e-8))
    except (ValueError, OverflowError):
        return float("nan")


def straddle_expected_move(straddle_price: float, spot: float) -> float:
    """Market convention for the implied move [A11]: straddle price / spot.

    Under Black-Scholes an at-the-money straddle costs about 0.8 * sigma * sqrt(T) * S, which is also the expected
    absolute move E|S_T - S| = sqrt(2/pi) * sigma * sqrt(T) * S. So the ratio approximates the expected absolute
    percentage move until expiry. It is a convention, not an exact identity.
    """
    return straddle_price / spot if spot > 0 else float("nan")
