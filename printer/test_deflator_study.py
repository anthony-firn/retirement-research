"""Synthetic checks for the rebalancing schedule and the spending-plan math in deflator_study.py."""
import unittest

import numpy as np

import deflator_study as ds


def months_from(first, n):
    out = [first]
    for _ in range(n - 1):
        out.append(ds.next_month(out[-1]))
    return out


class Rebalancing(unittest.TestCase):
    def setUp(self):
        self.months = months_from("2001-01", 26)            # Jan 2001 .. Feb 2003
        self.rets = {"A": {m: 0.01 for m in self.months}, "B": {m: 0.0 for m in self.months}}
        self.alloc = {"A": 50, "B": 50}

    def test_monthly_is_the_weighted_average(self):
        r = ds.window_returns(self.alloc, self.rets, self.months, 0, 26, 1)
        np.testing.assert_allclose(r, 0.005)

    def test_yearly_drifts_within_the_year_and_resets_in_january(self):
        r = ds.window_returns(self.alloc, self.rets, self.months, 0, 26, 12)
        k = np.arange(12)
        drift = (0.5 * 1.01 ** (k + 1) + 0.5) / (0.5 * 1.01 ** k + 0.5) - 1
        np.testing.assert_allclose(r[:12], drift)
        np.testing.assert_allclose(r[12:24], drift)          # January 2002 starts again from 50/50
        np.testing.assert_allclose(r[24:26], drift[:2])

    def test_window_starts_fresh_mid_year(self):
        r = ds.window_returns(self.alloc, self.rets, self.months, 4, 10, 12)   # May 2001: 8 months to January
        k = np.arange(8)
        drift = (0.5 * 1.01 ** (k + 1) + 0.5) / (0.5 * 1.01 ** k + 0.5) - 1
        np.testing.assert_allclose(r[:8], drift)
        np.testing.assert_allclose(r[8:], drift[:2])

    def test_never_is_buy_and_hold(self):
        r = ds.window_returns(self.alloc, self.rets, self.months, 0, 26, 0)
        value = np.cumprod(1 + r)
        np.testing.assert_allclose(value, 0.5 * 1.01 ** np.arange(1, 27) + 0.5)

    def test_wrapped_window_rebalances_at_the_join(self):
        r = ds.window_returns(self.alloc, self.rets, self.months, 24, 4, 0)    # Jan, Feb 2003, then Jan, Feb 2001 again
        drift = [(0.5 * 1.01 ** (k + 1) + 0.5) / (0.5 * 1.01 ** k + 0.5) - 1 for k in range(2)]
        np.testing.assert_allclose(r, drift + drift)

    def test_two_yearly_resets_in_even_januaries(self):
        r = ds.window_returns(self.alloc, self.rets, self.months, 0, 26, 24)
        k = np.arange(14)
        drift = (0.5 * 1.01 ** (k + 1) + 0.5) / (0.5 * 1.01 ** k + 0.5) - 1
        np.testing.assert_allclose(r[:12], drift[:12])        # fresh at the window's start (January 2001)
        np.testing.assert_allclose(r[12:26], drift)           # reset in January 2002, then no reset in January 2003


class Spending(unittest.TestCase):
    def test_flat_history_spends_evenly(self):
        months = months_from("2001-01", 24)
        rets = {"A": {m: 0.0 for m in months}}
        G, A = ds.spending_windows({"A": 100}, rets, months, np.ones(25), 120, 12)
        np.testing.assert_allclose(G, 1.0)
        np.testing.assert_allclose(A, 120.0)
        np.testing.assert_allclose(ds.spending_rates(G, A, 0.0), 1 / 120)
        np.testing.assert_allclose(ds.spending_rates(G, A, 0.25), 0.75 / 120)

    def test_constant_real_growth_is_an_annuity(self):
        months = months_from("2001-01", 12)
        rets = {"A": {m: 0.006 for m in months}}
        deflator = 1.001 ** np.arange(13)                  # 0.1% inflation a month
        g = 1.006 / 1.001
        G, A = ds.spending_windows({"A": 100}, rets, months, deflator, 60, 1)
        np.testing.assert_allclose(G, g ** 60)
        np.testing.assert_allclose(A, sum(g ** (60 - t) for t in range(60)))

    def test_spending_leaves_exactly_the_target(self):
        rng = np.random.default_rng(7)
        months = months_from("1990-01", 48)
        rets = {"A": dict(zip(months, rng.normal(0.006, 0.04, 48))), "B": dict(zip(months, rng.normal(0.002, 0.01, 48)))}
        deflator = np.cumprod(np.r_[1.0, 1 + rng.normal(0.002, 0.002, 48)])
        alloc, h, drag = {"A": 60, "B": 40}, 70, 0.01
        G, A = ds.spending_windows(alloc, rets, months, deflator, h, 12, drag)
        for s in (0, 30, 47):                              # 30 and 47 wrap past the end
            S = ds.spending_rates(G, A, 0.4)[s] * 1000
            r = ds.window_returns(alloc, rets, months, s, h, 12)
            b = 1000.0
            for t in range(h):
                i = (s + t) % 48
                b = (b - S) * (1 + r[t] - drag / 12) * deflator[i] / deflator[i + 1]
                self.assertGreaterEqual(b, 0.0)
            self.assertAlmostEqual(b, 400.0, places=6)

    def test_cannot_keep_more_than_it_grows_to(self):
        self.assertEqual(ds.spending_rates(np.array([0.8]), np.array([50.0]), 1.0)[0], 0.0)


if __name__ == "__main__":
    unittest.main()
