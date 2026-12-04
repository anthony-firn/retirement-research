"""Synthetic checks of the rent-or-buy engine: answers worked out by hand."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rent_vs_buy as rvb  # noqa: E402

P, R = 100_000.0, 1_000.0
BASE = dict(down=1.0, closing=0.03, selling=0.06, tax=0.0, cap=None, insurance=0.0, upkeep=0.0, hoa=0.0, pmi=0.0, term=30,
            drag=0.0, refi=False)


def flat(years):
    n = years * 12
    return [1.0] * (n + 1), [1.0] * (n + 1), [1.0] * (n + 1), [0.0] * n


class Engine(unittest.TestCase):
    def test_payment(self):
        self.assertAlmostEqual(rvb.payment(100_000, 0.06, 360), 599.55, places=2)
        self.assertAlmostEqual(rvb.payment(120_000, 0.0, 120), 1_000.0)
        self.assertEqual(rvb.payment(0, 0.06, 360), 0.0)

    def test_cash_purchase(self):
        # No loan and no costs: the buyer invests the rent they don't pay; the renter invested the price plus closing.
        home, rentp, cpi, ret = flat(2)
        (b1, w1), (b2, w2) = rvb.simulate(BASE, P, R, 0.06, home, rentp, cpi, ret, 2)
        self.assertAlmostEqual(b2, P * 0.94 + 24 * R)
        self.assertAlmostEqual(w2, P * 1.03)

    def test_loan_paid_off(self):
        # A one-year loan is gone after twelve payments; the renter invested every payment.
        o = dict(BASE, down=0.2, term=1)
        home, rentp, cpi, ret = flat(1)
        [(b, w)] = rvb.simulate(o, P, 0.0, 0.06, home, rentp, cpi, ret, 1)
        self.assertAlmostEqual(b, P * 0.94, places=6)
        self.assertAlmostEqual(w, P * 0.23 + 12 * rvb.payment(80_000, 0.06, 12), places=6)

    def test_assessment_cap(self):
        # Tax on a base that grows 2% a year while prices rise 10% and CPI 5%; the renter invests the tax the owner pays.
        o = dict(BASE, tax=0.01, cap=0.02)
        n = 24
        home = [1.10 ** (k / 12) for k in range(n + 1)]
        cpi = [1.05 ** (k / 12) for k in range(n + 1)]
        rows = rvb.simulate(o, P, 0.0, 0.06, home, [1.0] * (n + 1), cpi, [0.0] * n, 2)
        self.assertAlmostEqual(rows[1][1] * cpi[24], P * 1.03 + 0.01 * P + 0.01 * P * 1.02, places=6)
        uncapped = rvb.simulate(dict(o, cap=None), P, 0.0, 0.06, home, [1.0] * (n + 1), cpi, [0.0] * n, 2)
        self.assertGreater(uncapped[1][1], rows[1][1])

    def test_cap_never_above_market(self):
        o = dict(BASE, tax=0.01, cap=0.02)
        n = 24
        home = [0.5] * (n + 1)
        home[0] = 1.0                                # value halves after the first month
        rows = rvb.simulate(o, P, 0.0, 0.06, home, [1.0] * (n + 1), [1.0] * (n + 1), [0.0] * n, 2)
        self.assertAlmostEqual(rows[1][1], P * 1.03 + 0.01 * P / 12 * (1 + 23 * 0.5), places=6)

    def test_pmi(self):
        self.assertGreater(rvb.first_month(dict(BASE, down=0.1, pmi=0.005, tax=0.0), P, R, 0.06)["pmi"], 0)
        self.assertEqual(rvb.first_month(dict(BASE, down=0.2, pmi=0.005, tax=0.0), P, R, 0.06)["pmi"], 0)
        home, rentp, cpi, ret = flat(1)
        with_pmi = rvb.simulate(dict(BASE, down=0.1, pmi=0.005), P, 0.0, 0.06, home, rentp, cpi, ret, 1)
        without = rvb.simulate(dict(BASE, down=0.1), P, 0.0, 0.06, home, rentp, cpi, ret, 1)
        self.assertAlmostEqual(with_pmi[0][1] - without[0][1], 12 * 0.005 * 90_000 / 12, places=6)

    def test_refinance(self):
        home, rentp, cpi, ret = flat(2)
        o = dict(BASE, down=0.2, refi=True)
        lower = [0.06] * 12 + [0.045] * 13
        small = [0.06] * 12 + [0.055] * 13
        keep = rvb.simulate(o, P, 0.0, 0.06, home, rentp, cpi, ret, 2, [0.06] * 25)
        refi = rvb.simulate(o, P, 0.0, 0.06, home, rentp, cpi, ret, 2, lower)
        self.assertLess(refi[1][1], keep[1][1])               # smaller payments: the renter invests less
        self.assertEqual(rvb.simulate(o, P, 0.0, 0.06, home, rentp, cpi, ret, 2, small), keep)   # under a point: no refinance
        self.assertEqual(rvb.simulate(dict(o, refi=False), P, 0.0, 0.06, home, rentp, cpi, ret, 2, lower), keep)

    def test_from_today_flat_history(self):
        # Flat real history with 0% inflation is the same as one flat simulation, for every window.
        n = 36
        s = dict(home=[1.0] * (n + 1), rent=[1.0] * (n + 1), cpi=[1.0] * (n + 1), ret=[0.0] * n, rate=[6.0] * (n + 1))
        o = dict(BASE, down=0.2, rate=0.06, inflation=0.0)
        rows = rvb.from_today(o, P, R, s, max_years=3)
        home, rentp, cpi, ret = flat(3)
        lead = [b - w for b, w in rvb.simulate(o, P, R, 0.06, home, rentp, cpi, ret, 3)]
        self.assertEqual([r["windows"] for r in rows], [25, 13, 1])
        for row, x in zip(rows, lead):
            self.assertAlmostEqual(row["median"], x, places=6)
            self.assertEqual(row["ahead"], 1.0 if x > 0 else 0.0)

    def test_quarterly_levels_and_quantile(self):
        lv = rvb.quarterly_levels([100])
        self.assertAlmostEqual(lv[1], 1.01 ** (1 / 3))
        self.assertAlmostEqual(lv[3], 1.01)
        self.assertEqual(rvb.quantile([1.0, 2.0, 3.0, 4.0], 0.5), 2.5)
        self.assertAlmostEqual(rvb.quantile([0.0, 10.0], 0.1), 1.0)


if __name__ == "__main__":
    unittest.main()
