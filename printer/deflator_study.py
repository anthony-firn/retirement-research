"""Does it matter whose inflation we measure? Real results of a portfolio lineup deflated by CPI-U and by personal budgets.

Portfolios are built from month-end values in lab/hist_long.json (testfol SIM histories, already public in the research
repository) and rebalanced on a calendar schedule, yearly by default like the store-of-value research (--rebalance). DBMF
starts in 2000; before that it follows 0.6 x KMLM + 0.4 x T-bills, the same fallback the store-of-value research used.
Expense ratios that the SIM series remove are charged back.

  python3 printer/deflator_study.py compare BUDGET.json [BUDGET2.json ...] [--start 1988-01] [--regional] [--rebalance yearly]
                                    [--out OUT.json]
  python3 printer/deflator_study.py export-site OUT.json    # public fund returns + CPI categories for evolvetech.dev

The website also turns a plan (age, age to plan to, savings, how much to leave) into the monthly spending each portfolio
could have paid in every historical window: spending_windows() and spending_rates() are the reference for that math.

Results are before tax. Taxes are levied on nominal dollars, which do not depend on the deflator, so the difference between
deflators carries over to after-tax results.
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import personal_inflation as pi  # noqa: E402
ROOT = pi.ROOT
# Provider SIMs that remove their expenses: charge back present-day fees (same table as the store-of-value research).
ZERO_ER = {**{n: .0005 for n in ["VTVSIM", "VBRSIM", "VUGSIM", "VOESIM", "VOTSIM", "VBKSIM"]},
           "VVSIM": .0003, "VOSIM": .0003, "VBSIM": .0003, "IWCSIM": .006, "GLDSIM": .0009, "SLVSIM": .003}
# Neutral research names only: no household notes, holdings or amounts belong in this public-facing lineup.
LINEUP = {
    "T-bills (cash)": ("Building block", {"TBILL": 100}),
    "Short Treasuries": ("Building block", {"SHYSIM": 100}),
    "Intermediate Treasuries": ("Building block", {"IEFSIM": 100}),
    "Long Treasuries": ("Building block", {"TLTSIM": 100}),
    "Gold": ("Building block", {"GLDSIM": 100}),
    "US stocks": ("Building block", {"VTISIM": 100}),
    "Energy stocks": ("Building block", {"XLESIM": 100}),
    "60/40 stocks and Treasuries": ("Classic mix", {"VTISIM": 60, "IEFSIM": 40}),
    "Permanent portfolio": ("Classic mix", {"VTISIM": 25, "TLTSIM": 25, "GLDSIM": 25, "TBILL": 25}),
    "E9": ("Research: steady", {"IEISIM": 35, "SHYSIM": 24, "XLVSIM": 12, "KMLMSIM": 10, "XLESIM": 8, "GLDSIM": 6, "TQQQSIM": 4, "TMFSIM": 1}),
    "E9-FR B": ("Research: steady", {"IEISIM": 35, "SHYSIM": 22, "KMLMSIM": 12, "XLVSIM": 10, "GLDSIM": 8, "XLESIM": 5, "IEFSIM": 4, "TQQQSIM": 4}),
    "R4": ("Research: store of value", {"IEISIM": 33, "SHYSIM": 18, "DBMFSIM": 14, "GLDSIM": 13, "XLESIM": 8, "XLVSIM": 6, "KMLMSIM": 5, "TQQQSIM": 3}),
    "F3": ("Research: store of value", {"IEISIM": 35, "DBMFSIM": 30, "XLESIM": 10, "GLDSIM": 6, "SHYSIM": 6, "TYDSIM": 6, "TQQQSIM": 5, "KMLMSIM": 2}),
    "F3-T2": ("Research: store of value", {"IEISIM": 35, "DBMFSIM": 25, "XLESIM": 10, "KMLMSIM": 7, "GLDSIM": 6, "SHYSIM": 6, "TYDSIM": 6, "TQQQSIM": 5}),
    "Crisis-Hedged 12": ("Research: income", {"DBMFSIM": 25, "KMLMSIM": 16, "GLDSIM": 15, "VBRSIM": 15, "XLVSIM": 13, "TYDSIM": 11, "TQQQSIM": 5}),
    "MP-2": ("Research: income", {"DBMFSIM": 27, "VBRSIM": 27, "GDESIM": 21, "KMLMSIM": 15, "GLDSIM": 8, "TQQQSIM": 2}),
    "S12": ("Research: growth", {"KMLMSIM": 35, "VBRSIM": 19, "TYDSIM": 14, "GLDSIM": 14, "XLVSIM": 9, "TQQQSIM": 5, "UUPSIM": 3, "GSGSIM": 1}),
}
RECONSTRUCTED = {"DBMFSIM": "2000-01"}
REBALANCE = {"monthly": 1, "quarterly": 3, "twice-yearly": 6, "yearly": 12, "two-yearly": 24, "never": 0}


def month_end_returns(tickers):
    """{ticker: {YYYY-MM: monthly total return}} from the last value in each calendar month."""
    raw = json.loads((ROOT / "lab/hist_long.json").read_text())
    out = {}
    for name in set(tickers) | {"TBILL", "KMLMSIM"}:
        s = raw[name]
        last = {}
        for t, v in zip(s["t"], s["v"]):
            last[dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m")] = float(v)
        months = sorted(last)
        if dt.datetime.fromtimestamp(s["t"][-1], dt.timezone.utc).day < 25:   # history stops mid-month: drop the partial month
            months = months[:-1]
        fee = ZERO_ER.get(name, 0.0)
        out[name] = {m: (last[m] / last[p]) * (1 - fee) ** (1 / 12) - 1 for p, m in zip(months, months[1:])}
    dbmf = out.get("DBMFSIM")
    if dbmf is not None:
        for m, r in out["KMLMSIM"].items():
            if m <= RECONSTRUCTED["DBMFSIM"] and m not in dbmf and m in out["TBILL"]:   # its first month has no full return
                dbmf[m] = 0.6 * r + 0.4 * out["TBILL"][m]
    return out


def window_returns(alloc, rets, months, s, h, every):
    """Monthly returns of `alloc` over h months starting at months[s], rebalanced on a calendar schedule.

    Weights are reset at the window's start, at the start of each month whose absolute month number (year * 12 + month - 1)
    is a multiple of `every` (1 monthly, 3 quarterly, 6 twice a year, 12 each January, 24 January of even years; 0 never),
    and where a window runs past the last month and continues from months[0]. Withdrawals are taken pro rata, so they do
    not change the weights.
    """
    n = len(months)
    tickers = list(alloc)
    w = np.array([alloc[t] for t in tickers], float); w /= w.sum()
    absolute = [int(m[:4]) * 12 + int(m[5:]) - 1 for m in months]
    hold, out = w.copy(), np.empty(h)
    for t in range(h):
        i = (s + t) % n
        if t and (i == 0 or (every and absolute[i] % every == 0)):
            hold = w * hold.sum()
        before = hold.sum()
        hold = hold * np.array([1 + rets[x][months[i]] for x in tickers])
        out[t] = hold.sum() / before - 1
    return out


def lineup_returns(lineup=LINEUP, last=None, every=12):
    rets = month_end_returns({t for _, alloc in lineup.values() for t in alloc})
    out = {}
    for name, (group, alloc) in lineup.items():
        months = sorted(set.intersection(*(set(rets[t]) for t in alloc)))
        months = [m for m in months if m >= "1955-02" and (last is None or m <= last)]
        out[name] = dict(group=group, alloc=alloc, months=months, r=window_returns(alloc, rets, months, 0, len(months), every),
                         rets={t: rets[t] for t in alloc},
                         reconstructed_before=max([RECONSTRUCTED[t] for t in alloc if t in RECONSTRUCTED], default=None))
    return out


def spending_windows(alloc, rets, months, deflator, h, every, drag=0.0):
    """For a plan of h months starting in every month of `months` (wrapping to the start), the real growth of $1 kept (G)
    and the real value at the end of $1 spent at the start of every month (A). deflator: len(months) + 1 levels.

    Spending S a month (in the deflator's dollars) from savings B that leaves E at the end: B * G - S * A = E, so
    S = max(0, (B * G - E) / A). A plan that still holds E >= 0 at the end never ran dry on the way.
    """
    n = len(months)
    d = np.asarray(deflator, float)
    G, A = np.empty(n), np.empty(n)
    for s in range(n):
        r = window_returns(alloc, rets, months, s, h, every)
        g_all, a_all = 1.0, 0.0
        for t in range(h):
            i = (s + t) % n
            g = (1 + r[t] - drag / 12) * d[i] / d[i + 1]
            g_all *= g
            a_all = (a_all + 1) * g
        G[s], A[s] = g_all, a_all
    return G, A


def spending_rates(G, A, keep):
    """Monthly spending per $1 of savings in each window when `keep` dollars per $1 should be left at the end."""
    return np.maximum(0.0, (G - keep) / A)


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


def prev_month(m):
    y, mo = int(m[:4]), int(m[5:])
    return f"{y - 1}-12" if mo == 1 else f"{y}-{mo - 1:02d}"


def compare(budgets, start, end=None, regional=False, every=12):
    months, levels = pi.categories(regional)
    end = end or months[-1]
    deflators = {"CPI-U": pi.cpi_budget(), **{b.get("short", b["name"]): b for b in budgets}}
    port = lineup_returns(last=end, every=every)
    rows = []
    for name, p in port.items():
        sel = [i for i, m in enumerate(p["months"]) if start <= m <= end]
        if not sel or p["months"][sel[0]] != start:
            continue
        first = prev_month(p["months"][sel[0]])
        r = window_returns(p["alloc"], p["rets"], p["months"][sel[0]:sel[-1] + 1], 0, len(sel), every)   # fresh weights at start
        row = dict(portfolio=name, group=p["group"])
        for label, b in deflators.items():
            _, idx, _ = pi.index(b, months, levels, first, p["months"][sel[-1]])
            row[label] = metrics(r, idx)
        rows.append(row)
    return dict(start=start, end=end, regional=regional, deflators=list(deflators), rows=rows)


def pareto(points):
    """Indices of points not beaten on both higher return and lower risk: [(risk, ret)]."""
    keep = []
    for i, (x, y) in enumerate(points):
        if not any((x2 <= x and y2 >= y) and (x2 < x or y2 > y) for j, (x2, y2) in enumerate(points) if j != i):
            keep.append(i)
    return keep


def site_funds(last):
    """{fund: (first month, [monthly returns])} for every fund in the lineup, each a run of consecutive months up to `last`."""
    rets = month_end_returns({t for _, alloc in LINEUP.values() for t in alloc})
    out = {}
    for t in sorted({t for _, alloc in LINEUP.values() for t in alloc}):
        months = [m for m in sorted(rets[t]) if m >= "1955-02" and m <= last]
        assert all(b == next_month(a) for a, b in zip(months, months[1:])), f"{t} has a gap"
        out[t] = (months[0], [rets[t][m] for m in months])
    return out


def next_month(m):
    y, mo = int(m[:4]), int(m[5:])
    return f"{y + 1}-01" if mo == 12 else f"{y}-{mo + 1:02d}"


def export_site(path):
    months, levels = pi.categories(False)
    funds = site_funds(months[-1])
    data = dict(
        built=dt.date.today().isoformat(), first=months[0], last=months[-1],
        categories={k: dict(label=pi.CATALOG[k][0], series=pi.CATALOG[k][1],
                            change=[round(float(levels[k][i] / levels[k][i - 1] - 1), 6) for i in range(1, len(months))])
                    for k in pi.CATALOG},
        funds={t.removesuffix("SIM"): dict(first=f, r=[round(float(x), 6) for x in r]) for t, (f, r) in funds.items()},
        portfolios=[dict(name=n, group=group, alloc={t.removesuffix("SIM"): v for t, v in alloc.items()},
                         reconstructed_before=max([RECONSTRUCTED[t] for t in alloc if t in RECONSTRUCTED], default=None))
                    for n, (group, alloc) in LINEUP.items()],
        notes=["Category changes: BLS CPI-U, US city average, not seasonally adjusted (via FRED and the BLS public API). Detailed "
               "series start later than their parents; earlier months follow the parent. Quarterly 1950s-60s data and the "
               "missing October 2025 are interpolated geometrically.",
               "Fund returns: month-end values of testfol.io SIM histories published in the retirement-research repository "
               "(lab/hist_long.json), with present-day fees charged back where the SIM removes them. DBMF before 2000 is "
               "reconstructed as 0.6 x KMLM + 0.4 x T-bills. Portfolios are rebalanced in the page. Before tax."])
    data["categories_first_change"] = months[1]
    Path(path).write_text(json.dumps(data, separators=(",", ":")))
    print(f"wrote {path}: {len(data['funds'])} funds, {len(data['portfolios'])} portfolios, {len(pi.CATALOG)} categories, "
          f"{months[1]}..{months[-1]}, {Path(path).stat().st_size / 1e3:.0f} kB")


FIXTURE_BUDGET = {"lines": [   # synthetic: exercises every line kind; not anyone's budget
    {"key": "rent", "monthly": 900}, {"key": "mortgage", "monthly": 700, "fixed": True, "years_left": 5},
    {"key": "property_tax", "monthly": 300, "cap": 0.02}, {"key": "health_insurance", "monthly": 250, "rate": 0.03},
    {"key": "groceries", "monthly": 500}, {"key": "energy", "monthly": 200}, {"key": "everything", "monthly": 600}]}


def fixture(path):
    """Expected values for tools/test_retirement_lab.mjs in the website repository."""
    months, levels = pi.categories(False)
    base, n = "1989-12", 240
    _, idx, _ = pi.index(FIXTURE_BUDGET, months, levels, base, months[months.index(base) + n])
    out = dict(budget=FIXTURE_BUDGET, base=base, n=n, index={k: float(idx[k]) for k in (0, 1, 12, 59, 60, 61, 120, 240)},
               rate=pi.annual_rate(idx), metrics={}, windows=[], spending={})
    rets = {}
    for t, (f, r) in site_funds(months[-1]).items():   # the 6-decimal returns the page receives
        m = f
        rets[t] = {}
        for x in r:
            rets[t][m] = round(float(x), 6); m = next_month(m)
    budgets = (("cpi", pi.cpi_budget()), ("fixture", FIXTURE_BUDGET))
    for name in ("US stocks", "F3"):
        alloc = LINEUP[name][1]
        hist = sorted(m for m in set.intersection(*(set(rets[t]) for t in alloc)) if m >= "1988-02")
        defl = {label: pi.index(b, months, levels, prev_month(hist[0]), hist[-1])[1] for label, b in budgets}
        for every in (1, 12, 0):
            r = window_returns(alloc, rets, hist, 0, len(hist), every)
            for label, _ in budgets:
                out["metrics"][f"{name}|{label}|{every}"] = dict(start=hist[0], end=hist[-1], every=every, **metrics(r, defl[label]))
        n_hist = len(hist)
        if name == "F3":
            for s, h, every in ((0, 30, 12), (5, 30, 3), (5, 40, 24), (n_hist - 10, 30, 12), (n_hist - 10, 30, 0), (n_hist - 3, n_hist + 9, 1)):
                out["windows"].append(dict(name=name, start=hist[0], end=hist[-1], s=s, h=h, every=every,
                                           r=[float(x) for x in window_returns(alloc, rets, hist, s, h, every)]))
        for label, _ in budgets:
            plans = [(360, 12, 0.005)] + ([(300, 0, 0.0), (480, 3, 0.01)] if name == "F3" and label == "cpi" else [])
            for h, every, drag in plans:
                G, A = spending_windows(alloc, rets, hist, defl[label], h, every, drag=drag)
                pick = (0, 1, 100, n_hist - 1)
                out["spending"][f"{name}|{label}|{every}"] = dict(
                    start=hist[0], end=hist[-1], h=h, every=every, drag=drag, G={s: float(G[s]) for s in pick},
                    A={s: float(A[s]) for s in pick},
                    rates={str(keep): [float(np.quantile(spending_rates(G, A, keep), q)) for q in (0, 0.1, 0.5, 0.9)] for keep in (0.0, 0.5)})
    Path(path).write_text(json.dumps(out, indent=1))
    print("wrote", path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compare"); c.add_argument("budgets", nargs="+"); c.add_argument("--start", default="1988-02")
    c.add_argument("--end"); c.add_argument("--regional", action="store_true"); c.add_argument("--out")
    c.add_argument("--rebalance", choices=REBALANCE, default="yearly")
    e = sub.add_parser("export-site"); e.add_argument("out"); e.add_argument("--fixture")
    a = ap.parse_args()
    if a.cmd == "export-site":
        export_site(a.out)
        return fixture(a.fixture) if a.fixture else None
    budgets = [json.loads(Path(b).read_text()) for b in a.budgets]
    res = compare(budgets, a.start, a.end, a.regional, REBALANCE[a.rebalance])
    labels = res["deflators"]
    print(f"Real results {res['start']}..{res['end']} (before tax, rebalanced {a.rebalance})"
          f"{' - Pacific categories from 2018' if a.regional else ''}")
    print(f"{'portfolio':28s}" + "".join(f"| {l[:22]:>22s} CAGR  drop  long" for l in labels))
    for row in res["rows"]:
        print(f"{row['portfolio']:28s}" + "".join(
            f"| {'':>22s}{row[l]['real_cagr']:5.2%} {row[l]['worst_real_drop']:6.1%} {row[l]['longest_real_drawdown_years']:4.1f}"
            for l in labels))
    if a.out:
        Path(a.out).write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
