import math

import numpy as np
import pandas as pd
import pytest

from earnings_strangle.metrics import assign_split, bootstrap_mean, breakeven_half_spread, mean_ko_return


def test_breakeven_bisection_finds_zero_crossing():
    assert breakeven_half_spread(lambda h: 0.05 - h / 100) == pytest.approx(5.0, abs=1e-9)


def test_breakeven_nan_if_losing_without_costs_and_inf_if_always_winning():
    assert math.isnan(breakeven_half_spread(lambda h: -0.01 - h))
    assert math.isinf(breakeven_half_spread(lambda h: 1.0))


def test_bootstrap_interval_contains_mean_and_is_reproducible():
    values = np.random.default_rng(1).normal(0.02, 0.1, 200)
    first = bootstrap_mean(values, 2000, 7, 0.95)
    assert first == bootstrap_mean(values, 2000, 7, 0.95)
    assert first[1] < first[0] < first[2]


def test_mean_ko_return_applies_spread_on_both_sides():
    frame = pd.DataFrame({"ko100_gross_return": [1.0, -1.0]})
    assert mean_ko_return(frame, 100, 0.0) == pytest.approx(0.0)
    assert mean_ko_return(frame, 100, 10.0) == pytest.approx((2 * 0.9 / 1.1 - 1 + -1) / 2)


def test_assign_split_is_chronological():
    dates = pd.Series(["2024-03-01", "2025-06-30", "2025-07-01", "2026-01-15"])
    splits = {"development": ["2024-03-01", "2025-06-30"], "test": ["2025-07-01", None]}
    assert list(assign_split(dates, splits)) == ["development", "development", "test", "test"]
