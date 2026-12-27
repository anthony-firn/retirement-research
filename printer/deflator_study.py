"""Real-return metrics deflated by CPI-U or by a personal price index, and the CPI category export for the website.

  python3 printer/deflator_study.py export-site OUT.json [--fixture FIX.json]   # BLS CPI categories for the website

metrics() deflates a monthly return series by any price index from personal_inflation.py. The portfolio comparison that
used to run here was withdrawn on 2026-12-27 with the rest of the portfolio research (see README.md); it returns when
rebuilt on open data. Results are before tax.
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import personal_inflation as pi  # noqa: E402


def drawdowns(real):
    """Real drawdown episodes as (depth, months from peak to recovery or to the end)."""
    peak, start, depth, eps = real[0], 0, 0.0, []
    for i, v in enumerate(real):
        if v >= peak:
            if i - start > 1 or depth < 0:
                eps.append((depth, i - start))
            peak, start, depth = v, i, 0.0
        else:
            depth = min(depth, v / peak - 1)
    if depth < 0:
        eps.append((depth, len(real) - 1 - start))
    return eps


def metrics(r, deflator_index):
    """r: monthly nominal returns for months 1..n; deflator_index: n+1 levels starting at the month before."""
    nominal = np.concatenate([[1.0], np.cumprod(1 + r)])
    real = nominal / deflator_index
    years = len(r) / 12
    eps = drawdowns(real)
    lengths = sorted((m for _, m in eps), reverse=True)
    high = np.maximum.accumulate(real)
    return dict(real_cagr=real[-1] ** (1 / years) - 1,
                worst_real_drop=min([d for d, _ in eps], default=0.0),
                longest_real_drawdown_years=(lengths[0] if lengths else 0) / 12,
                avg3_longest_years=float(np.mean((lengths + [0, 0, 0])[:3])) / 12,
                years_3pct_below_high=float((real < 0.97 * high).sum()) / 12,
                real_volatility=float(np.std(np.diff(np.log(real))) * np.sqrt(12)))


def export_site(path):
    """The website's inflation lab data: BLS CPI category changes only (US government data). Add a series here only if its
    source allows republishing it."""
    months, levels = pi.categories(False)
    data = dict(
        built=dt.date.today().isoformat(), first=months[0], last=months[-1],
        categories={k: dict(label=pi.CATALOG[k][0], series=pi.CATALOG[k][1],
                            change=[round(float(levels[k][i] / levels[k][i - 1] - 1), 6) for i in range(1, len(months))])
                    for k in pi.CATALOG},
        notes=["Category changes: BLS CPI-U, US city average, not seasonally adjusted (BLS public data API). Detailed "
               "series start later than their parents; earlier months follow the parent. Quarterly 1950s-60s data and the "
               "missing October 2025 are interpolated geometrically."])
    data["categories_first_change"] = months[1]
    Path(path).write_text(json.dumps(data, separators=(",", ":")))
    print(f"wrote {path}: {len(pi.CATALOG)} categories, {months[1]}..{months[-1]}, {Path(path).stat().st_size / 1e3:.0f} kB")


FIXTURE_BUDGET = {"lines": [   # synthetic: exercises every line kind; not anyone's budget
    {"key": "rent", "monthly": 900}, {"key": "mortgage", "monthly": 700, "fixed": True, "years_left": 5},
    {"key": "property_tax", "monthly": 300, "cap": 0.02}, {"key": "health_insurance", "monthly": 250, "rate": 0.03},
    {"key": "groceries", "monthly": 500}, {"key": "energy", "monthly": 200}, {"key": "everything", "monthly": 600}]}


def fixture(path):
    """Expected values for tools/test_retirement_lab.mjs in the website repository (personal index only: no portfolio data)."""
    months, levels = pi.categories(False)
    base, n = "1989-12", 240
    _, idx, _ = pi.index(FIXTURE_BUDGET, months, levels, base, months[months.index(base) + n])
    out = dict(budget=FIXTURE_BUDGET, base=base, n=n, index={k: float(idx[k]) for k in (0, 1, 12, 59, 60, 61, 120, 240)},
               rate=pi.annual_rate(idx))
    Path(path).write_text(json.dumps(out, indent=1))
    print("wrote", path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export-site"); e.add_argument("out"); e.add_argument("--fixture")
    a = ap.parse_args()
    export_site(a.out)
    if a.fixture:
        fixture(a.fixture)


if __name__ == "__main__":
    main()
