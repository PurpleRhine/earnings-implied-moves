"""MODEL [A9]: the Black-Scholes helpers are only used for description, but they must be internally consistent."""

import math

import pytest

from earnings_strangle.black_scholes import bs_price, implied_vol, straddle_expected_move


def test_put_call_parity():
    spot, strike, years, rate, vol = 100.0, 95.0, 0.1, 0.04, 0.6
    call = bs_price(spot, strike, years, rate, vol, "call")
    put = bs_price(spot, strike, years, rate, vol, "put")
    assert call - put == pytest.approx(spot - strike * math.exp(-rate * years), abs=1e-10)


@pytest.mark.parametrize("kind", ["call", "put"])
@pytest.mark.parametrize("vol", [0.15, 0.8, 2.5])
def test_implied_vol_round_trip(kind, vol):
    price = bs_price(250.0, 255.0, 3 / 365, 0.05, vol, kind)
    assert implied_vol(price, 250.0, 255.0, 3 / 365, 0.05, kind) == pytest.approx(vol, abs=1e-6)


def test_implied_vol_nan_below_intrinsic_value():
    assert math.isnan(implied_vol(4.0, 110.0, 100.0, 0.05, 0.03, "call"))


def test_implied_vol_nan_for_expired_or_missing_price():
    assert math.isnan(implied_vol(2.0, 100.0, 100.0, 0.0, 0.03, "call"))
    assert math.isnan(implied_vol(float("nan"), 100.0, 100.0, 0.1, 0.03, "call"))


def test_atm_straddle_approximates_expected_absolute_move():
    """[A11] straddle / spot ~ sqrt(2/pi) * sigma * sqrt(T) for an at-the-money straddle."""
    spot, years, vol = 100.0, 2 / 365, 0.9
    straddle = bs_price(spot, spot, years, 0.0, vol, "call") + bs_price(spot, spot, years, 0.0, vol, "put")
    expected_abs = math.sqrt(2 / math.pi) * vol * math.sqrt(years)
    assert straddle_expected_move(straddle, spot) == pytest.approx(expected_abs, rel=0.01)
