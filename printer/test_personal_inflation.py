"""Unit checks for printer/personal_inflation.py on synthetic prices (no downloads). Run: python3 -m unittest printer/test_personal_inflation.py"""
import contextlib
import datetime as dt
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import personal_inflation as pi  # noqa: E402

MONTHS = pi.month_list("2000-01", "2009-12")
N = len(MONTHS)
CPI = 100 * 1.03 ** (np.arange(N) / 12)            # 3%/yr, smooth
RENT = 100 * 1.05 ** (np.arange(N) / 12)           # 5%/yr
LEVELS = {k: CPI.copy() for k in pi.CATALOG}
LEVELS["rent"] = RENT


def budget(*lines):
    return {"lines": list(lines)}


class IndexMath(unittest.TestCase):
    def test_all_items_budget_is_cpi(self):
        _, idx, _ = pi.index(pi.cpi_budget(), MONTHS, LEVELS, "2000-01")
        np.testing.assert_allclose(idx, CPI / CPI[0])
        self.assertAlmostEqual(pi.annual_rate(idx), 0.03, places=10)

    def test_fixed_basket_of_cpi_lines(self):
        b = budget({"key": "everything", "monthly": 300}, {"key": "rent", "monthly": 100})
        _, idx, shares = pi.index(b, MONTHS, LEVELS, "2000-01")
        np.testing.assert_allclose(idx, 0.75 * CPI / CPI[0] + 0.25 * RENT / RENT[0])
        self.assertAlmostEqual(shares["rent"], 0.25)

    def test_fixed_dollar_line_does_not_inflate(self):
        b = budget({"key": "everything", "monthly": 500}, {"key": "mortgage", "monthly": 500, "fixed": True})
        _, idx, _ = pi.index(b, MONTHS, LEVELS, "2000-01")
        np.testing.assert_allclose(idx, 0.5 + 0.5 * CPI / CPI[0])

    def test_line_that_ends_leaves_without_a_jump(self):
        b = budget({"key": "everything", "monthly": 500}, {"key": "mortgage", "monthly": 500, "fixed": True, "years_left": 2})
        _, idx, _ = pi.index(b, MONTHS, LEVELS, "2000-01")
        monthly = idx[1:] / idx[:-1]
        cpi_monthly = CPI[1] / CPI[0]
        self.assertLess(monthly[22], cpi_monthly)              # still half fixed in month 23
        np.testing.assert_allclose(monthly[24:], cpi_monthly)  # after payoff: plain CPI growth, no drop at the end
        self.assertTrue((monthly > 1).all())

    def test_cap_follows_smaller_of_cap_and_cpi_yearly(self):
        b = budget({"key": "property_tax", "monthly": 100, "cap": 0.02})
        _, idx, _ = pi.index(b, MONTHS, LEVELS, "2000-01")
        self.assertEqual(idx[11], 1.0)                         # flat within the first year
        self.assertAlmostEqual(idx[12], 1.02)                  # CPI was 3%: capped at 2%
        self.assertAlmostEqual(idx[24], 1.02 ** 2)
        low = dict(LEVELS, everything=100 * 1.01 ** (np.arange(N) / 12))
        _, idx_low, _ = pi.index(b, MONTHS, low, "2000-01")
        self.assertAlmostEqual(idx_low[12], 1.01)              # CPI below the cap: CPI

    def test_rate_line(self):
        b = budget({"key": "fee", "monthly": 10, "rate": 0.04})
        _, idx, _ = pi.index(b, MONTHS, LEVELS, "2000-01")
        self.assertAlmostEqual(pi.annual_rate(idx), 0.04, places=10)

    def test_start_and_end_window(self):
        ms, idx, _ = pi.index(pi.cpi_budget(), MONTHS, LEVELS, "2003-01", "2005-01")
        self.assertEqual((ms[0], ms[-1], len(idx)), ("2003-01", "2005-01", 25))
        self.assertAlmostEqual(pi.annual_rate(idx), 0.03, places=10)

    def test_unknown_category_is_an_error(self):
        with self.assertRaises(KeyError):
            pi.index(budget({"key": "yachts", "monthly": 1}), MONTHS, LEVELS, "2000-01")

    def test_line_rates(self):
        b = budget({"key": "everything", "monthly": 300}, {"key": "rent", "monthly": 100})
        r = pi.line_rates(b, MONTHS, LEVELS, "2000-01")
        self.assertAlmostEqual(r["rent"]["rate"], 0.05, places=10)
        self.assertAlmostEqual(r["everything"]["share"], 0.75)


class SeriesHandling(unittest.TestCase):
    def test_fill_gaps_is_geometric_and_reports_months(self):
        out, filled = pi.fill_gaps({"2020-01": 100.0, "2020-04": 133.1})
        self.assertEqual(filled, ["2020-02", "2020-03"])
        self.assertAlmostEqual(out["2020-02"], 110.0, places=6)
        self.assertAlmostEqual(out["2020-03"], 121.0, places=6)

    def test_link_keeps_parent_changes_before_detail_starts(self):
        parent = {m: 100 * 1.01 ** i for i, m in enumerate(MONTHS)}
        detail = {m: 50 * 1.02 ** i for i, m in enumerate(MONTHS) if m >= "2005-01"}
        saved = pi.read_series
        pi.read_series = lambda s: {"P": parent, "D": detail}[s]
        try:
            levels = pi.link(["D", "P"], MONTHS)
        finally:
            pi.read_series = saved
        self.assertAlmostEqual(levels["2001-01"] / levels["2000-01"], 1.01 ** 12)
        self.assertAlmostEqual(levels["2006-01"] / levels["2005-01"], 1.02 ** 12)
        self.assertAlmostEqual(levels["2005-01"], parent["2005-01"])   # continuous at the link


class StudyHelpers(unittest.TestCase):
    def test_drawdowns_depth_and_length(self):
        import deflator_study as ds
        eps = ds.drawdowns(np.array([1.0, 1.1, 0.99, 1.05, 1.12, 1.0, 1.01]))
        self.assertEqual(len(eps), 2)
        self.assertAlmostEqual(eps[0][0], 0.99 / 1.1 - 1)
        self.assertEqual(eps[0][1], 3)                       # peak at 1, recovered at 4
        self.assertEqual(eps[1][1], 2)                       # unrecovered: counted to the end

    def test_metrics_deflate(self):
        import deflator_study as ds
        r = np.full(24, 1.05 ** (1 / 12) - 1)
        deflator = 1.02 ** (np.arange(25) / 12)
        m = ds.metrics(r, deflator)
        self.assertAlmostEqual(m["real_cagr"], 1.05 / 1.02 - 1, places=10)
        self.assertEqual(m["worst_real_drop"], 0.0)


BLS_ID = re.compile(r"^CUUR[0-9AS][0-9A-Z]{3}S[A-Z0-9]+$")   # CPI-U, not seasonally adjusted, monthly: area code + item code


class BlsSeries(unittest.TestCase):
    def test_every_series_is_a_bls_cpi_u_id(self):
        ids = {s for _, chain in pi.CATALOG.values() for s in chain} | set(pi.PACIFIC.values())
        self.assertEqual(sorted(s for s in ids if not BLS_ID.match(s)), [])

    def test_former_fred_ids_map_to_bls(self):
        chains = {k: chain for k, (_, chain) in pi.CATALOG.items()}
        self.assertEqual(chains["everything"], ["CUUR0000SA0"])
        self.assertEqual(chains["medical"], ["CUUR0000SAM"])
        self.assertEqual(chains["clothing"], ["CUUR0000SAA"])
        self.assertEqual(chains["recreation"], ["CUUR0000SAR", "CUUR0000SA0"])
        self.assertEqual(chains["personal_other"], ["CUUR0000SAG", "CUUR0000SA0"])
        self.assertEqual(chains["travel"], ["CUUR0000SETG01", "CUUR0000SAT"])
        self.assertEqual(chains["phone_internet"], ["CUUR0000SAE2", "CUUR0000SA0"])

    def test_requests_stay_within_the_keyless_limits_and_cover_every_year_once(self):
        first = {f"CUUR0000S{i:02d}": 1954 for i in range(30)} | {"CUUR0490SA0": 2017, "CUUR0490SAM": 2017}
        plan = pi.bls_requests(first, 2026)
        self.assertEqual(len(plan), 2 * 8 + 1)              # 30 series -> 2 batches x 8 ten-year windows; 1 for 2017-2026
        covered = {}
        for series, start, end in plan:
            self.assertLessEqual(len(series), pi.BLS_SERIES_PER_QUERY)
            self.assertLessEqual(end - start + 1, pi.BLS_YEARS_PER_QUERY)
            for s in series:
                for y in range(start, end + 1):
                    covered[(s, y)] = covered.get((s, y), 0) + 1
        self.assertEqual(covered, {(s, y): 1 for s, f in first.items() for y in range(f, 2027)})
        self.assertEqual(sorted({(a, b) for _, a, b in plan if a < 2017})[-1], (2014, 2023))
        self.assertIn((2024, 2026), {(a, b) for _, a, b in plan})

    def test_rows_keep_months_only_and_errors_raise(self):
        answer = {"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"seriesID": "X", "data": [
            {"year": "2020", "period": "M13", "value": "9"}, {"year": "2020", "period": "M02", "value": "2.5"},
            {"year": "2020", "period": "M01", "value": "-"}, {"year": "2020", "period": "S01", "value": "7"}]}]}}
        self.assertEqual(pi.bls_rows(answer), {"X": {"2020-02": 2.5}})
        with self.assertRaises(OSError):
            pi.bls_rows({"status": "REQUEST_NOT_PROCESSED", "message": ["daily threshold"]})

    def test_download_pages_merges_and_refreshes_only_recent_years(self):
        year = dt.date.today().year
        asked = []

        def fake_get(url, data=None):
            q = json.loads(data)
            asked.append((tuple(q["seriesid"]), int(q["startyear"]), int(q["endyear"])))
            series = [{"seriesID": s, "data": [{"year": str(y), "period": "M06", "value": str(y - 2000 + (s == "B"))}
                                               for y in range(int(q["startyear"]), int(q["endyear"]) + 1)]}
                      for s in q["seriesid"]]
            return json.dumps({"status": "REQUEST_SUCCEEDED", "Results": {"series": series}}).encode()

        saved = pi._get, pi.time.sleep
        pi._get, pi.time.sleep = fake_get, lambda _: None
        try:
            with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
                cache = Path(tmp)
                pi.bls_download({"A": year - 14, "B": year - 14}, cache, required=["A"])
                self.assertEqual(asked, [(("A", "B"), year - 14, year - 5), (("A", "B"), year - 4, year)])
                a = pi.read_csv(cache / "A.csv")
                self.assertEqual(len(a), 15)
                self.assertEqual(a[f"{year}-06"], year - 2000)
                asked.clear()
                pi.bls_download({"A": year - 14, "B": year - 14}, cache)               # cached: no requests
                self.assertEqual(asked, [])
                pi.bls_download({"A": year - 14, "B": year - 14}, cache, refresh=True)
                self.assertEqual(asked, [(("A", "B"), year - 1, year)])                # last two years only
                self.assertEqual(len(pi.read_csv(cache / "B.csv")), 15)                # merged, not replaced
        finally:
            pi._get, pi.time.sleep = saved

    def test_missing_required_series_writes_nothing(self):
        def empty_get(url, data=None):
            return json.dumps({"status": "REQUEST_SUCCEEDED", "Results": {"series": []}}).encode()

        saved = pi._get, pi.time.sleep
        pi._get, pi.time.sleep = empty_get, lambda _: None
        try:
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(OSError):
                    pi.bls_download({"R": 2020, "S": 2020}, Path(tmp), required=["R"])
                self.assertEqual(list(Path(tmp).iterdir()), [])
        finally:
            pi._get, pi.time.sleep = saved


if __name__ == "__main__":
    unittest.main()
