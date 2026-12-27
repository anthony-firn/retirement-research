"""Personal inflation: a price index for one budget instead of the average US basket.

Every budget line does one of four things:
  * follows a BLS CPI category (US city average; optionally the Pacific region's change from December 2017),
  * stays fixed in dollars (a fixed-rate mortgage payment) until it ends after `years_left`,
  * grows by the smaller of a cap and all-items CPI each year (California Proposition 13 property tax: `cap: 0.02`),
  * or grows at a set annual `rate` (a fee schedule, a premium tied to a pension's cost-of-living raise).

The index is chained monthly with the budget's quantities held fixed: a line's share of spending grows when its prices rise
faster, and a line that ends (a paid-off mortgage) leaves the shares without making the index jump. Because fixed and capped
lines restart at the start date, the index depends on when it starts: index(budget, start) answers "how much more does this
same life cost each month since `start`".

Household budgets live in the gitignored private/ folder and never ship. The public site uses this catalog with published BLS
spending weights and lets visitors enter their own mix in their browser.

Prices come from the BLS public data API (version 1, no key). It answers at most 25 series and 10 years per request and 25
requests a day, so `fetch` batches the series and splits their history into 10-year requests: a first download takes about
9 requests (8 for the national series back to 1954, 1 or 2 for the Pacific series), a later `--refresh` a few.

  python3 printer/personal_inflation.py fetch                 # download/refresh category series into lab/cpi/ (gitignored)
  python3 printer/personal_inflation.py report BUDGET.json    # personal vs CPI-U inflation over standard windows
  python3 printer/personal_inflation.py export OUT.json       # compact category history for the public site
"""
import argparse
import csv
import datetime as dt
import json
import time
import urllib.request
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "lab/cpi"
USER_AGENT = "retirement-research/1.0"
BLS_API = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
BLS_SERIES_PER_QUERY, BLS_YEARS_PER_QUERY, BLS_QUERIES_PER_DAY = 25, 10, 25   # limits of the keyless API (version 1)
FIRST = "1955-01"   # every category has a value (own or a parent's) from here on; some 1950s series are quarterly
FIRST_YEAR = 1954   # downloads start a year early so a quarterly series can be interpolated into January 1955

# key: (label, series chain). The first series is the most specific; months before it starts follow the next one.
CATALOG = {
    "rent": ("Rent", ["CUUR0000SEHA"]),
    "property_tax": ("Property tax", ["CUUR0000SEHC", "CUUR0000SAH1"]),      # home values track owners' equivalent rent
    "home_insurance": ("Home insurance", ["CUUR0000SEHD", "CUUR0000SAH1"]),
    "home_upkeep": ("Home upkeep and repairs", ["CUUR0000SAH3", "CUUR0000SAH1"]),
    "groceries": ("Groceries", ["CUUR0000SAF11"]),
    "dining": ("Eating out", ["CUUR0000SEFV"]),
    "energy": ("Electricity and gas", ["CUUR0000SAH21", "CUUR0000SAH2"]),
    "water_trash": ("Water, sewer and trash", ["CUUR0000SEHG", "CUUR0000SAH2"]),
    "phone_internet": ("Phone and internet", ["CUUR0000SAE2", "CUUR0000SA0"]),
    "gasoline": ("Gasoline", ["CUUR0000SETB01"]),
    "car_insurance": ("Car insurance", ["CUUR0000SETE", "CUUR0000SAS4"]),
    "car_upkeep": ("Car repairs", ["CUUR0000SETD"]),
    "car_purchase": ("Car replacement", ["CUUR0000SETA01"]),
    "travel": ("Airfare", ["CUUR0000SETG01", "CUUR0000SAT"]),
    "health_insurance": ("Health insurance", ["CUUR0000SAM2"]),              # medical care services; see note below
    "medical": ("Doctors, dental and drugs", ["CUUR0000SAM"]),
    "clothing": ("Clothing", ["CUUR0000SAA"]),
    "recreation": ("Recreation and hobbies", ["CUUR0000SAR", "CUUR0000SA0"]),
    "personal_other": ("Personal care and other", ["CUUR0000SAG", "CUUR0000SA0"]),
    "everything": ("Everything else (CPI-U)", ["CUUR0000SA0"]),
}
# BLS's own health insurance index uses a retained-earnings method that swings by double digits from year to year,
# so premiums follow medical care services instead.
PACIFIC = {     # Pacific-region change replaces the national change from December 2017 (BLS has none for phone and internet
                # or car repairs, and stopped some others; those categories follow the national change)
    "rent": "CUUR0490SEHA", "property_tax": "CUUR0490SEHC", "home_upkeep": "CUUR0490SAH3", "groceries": "CUUR0490SAF11",
    "dining": "CUUR0490SEFV", "energy": "CUUR0490SAH21", "water_trash": "CUUR0490SAH2", "gasoline": "CUUR0490SETB01",
    "medical": "CUUR0490SAM", "health_insurance": "CUUR0490SAM", "clothing": "CUUR0490SAA", "recreation": "CUUR0490SAR",
    "personal_other": "CUUR0490SAG", "everything": "CUUR0490SA0", "car_purchase": "CUUR0490SETA01",
    "car_insurance": "CUUR0490SETE",
}
PACIFIC_FROM = "2017-12"
CPI = "everything"


def month_list(first, last):
    y, m = int(first[:4]), int(first[5:])
    out = []
    while f"{y:04d}-{m:02d}" <= last:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def months_between(a, b):
    return (int(b[:4]) - int(a[:4])) * 12 + int(b[5:]) - int(a[5:])


# ---------------------------------------------------------------- downloads (BLS public API; one CSV per series)
def _get(url, data=None):
    headers = {"User-Agent": USER_AGENT, **({"Content-Type": "application/json"} if data else {})}
    return urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=60).read()


def bls_requests(first_years, last_year):
    """[(series, start year, end year)] that cover each series from its first year to last_year within the keyless API's
    limits: series that start in the same year share requests of at most BLS_SERIES_PER_QUERY series and
    BLS_YEARS_PER_QUERY years."""
    by_start = {}
    for s, y in first_years.items():
        by_start.setdefault(int(y), []).append(s)
    out = []
    for start, series in sorted(by_start.items()):
        series = sorted(series)
        for i in range(0, len(series), BLS_SERIES_PER_QUERY):
            for y in range(start, last_year + 1, BLS_YEARS_PER_QUERY):
                out.append((series[i:i + BLS_SERIES_PER_QUERY], y, min(y + BLS_YEARS_PER_QUERY - 1, last_year)))
    return out


def bls_rows(result):
    """{series: {YYYY-MM: value}} from one BLS API answer (monthly values only; no annual averages or missing values)."""
    if result.get("status") != "REQUEST_SUCCEEDED":
        raise OSError(f"BLS API: {result.get('status')}: {result.get('message')}")
    rows = {}
    for s in result["Results"]["series"]:
        for d in s["data"]:
            if d["period"].startswith("M") and d["period"] != "M13" and d["value"] not in ("-", ""):
                rows.setdefault(s["seriesID"], {})[f"{d['year']}-{d['period'][1:]}"] = float(d["value"])
    return rows


def read_csv(path):
    if not path.exists():
        return {}
    with open(path, newline="") as f:
        return {r[0][:7]: float(r[1]) for r in list(csv.reader(f))[1:] if len(r) == 2 and r[1] not in ("", ".")}


def bls_download(first_years, cache, refresh=False, max_age_days=None, required=()):
    """Download BLS series {id: first year} into cache/<id>.csv. A cached series is kept unless `refresh` (or it is older
    than max_age_days); then only its last two years are requested again and merged in. Nothing is written unless every
    request succeeds."""
    cache.mkdir(parents=True, exist_ok=True)
    plan_for = {}
    for s, first in first_years.items():
        path = cache / f"{s}.csv"
        have = read_csv(path)
        stale = refresh or (max_age_days is not None and path.exists()
                            and time.time() - path.stat().st_mtime > max_age_days * 86400)
        if have and not stale:
            continue
        plan_for[s] = max(int(first), int(max(have)[:4]) - 1) if have else int(first)
    plan = bls_requests(plan_for, dt.date.today().year)
    if len(plan) > BLS_QUERIES_PER_DAY:
        raise OSError(f"{len(plan)} BLS requests needed; the keyless API allows {BLS_QUERIES_PER_DAY} a day")
    rows = {}
    for series, start, end in plan:
        body = json.dumps({"seriesid": series, "startyear": str(start), "endyear": str(end)}).encode()
        for s, months in bls_rows(json.loads(_get(BLS_API, body))).items():
            rows.setdefault(s, {}).update(months)
        time.sleep(1)
    missing = [s for s in plan_for if s not in rows]
    if set(missing) & set(required):
        raise OSError(f"BLS returned no data for {sorted(set(missing) & set(required))}")
    for s in plan_for:
        if s in missing:
            print("BLS has no data for", s)
            continue
        merged = {**read_csv(cache / f"{s}.csv"), **rows[s]}
        with open(cache / f"{s}.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["observation_date", s])
            w.writerows((m + "-01", v) for m, v in sorted(merged.items()))
    print(f"BLS: {len(plan)} requests, {len(plan_for) - len(missing)} series updated")


def fetch(refresh=False, regional=True):
    national = {s for _, chain in CATALOG.values() for s in chain}
    wanted = {s: FIRST_YEAR for s in national}
    if regional:
        wanted.update({s: int(PACIFIC_FROM[:4]) for s in PACIFIC.values()})
    bls_download(wanted, CACHE, refresh, max_age_days=30, required=national)


def read_series(series):
    return read_csv(CACHE / f"{series}.csv")


# ---------------------------------------------------------------- category levels
def fill_gaps(values, months=None):
    """Geometric interpolation across missing months inside a series (quarterly 1950s-60s data; BLS skipped October 2025)."""
    known = sorted(values)
    out, filled = dict(values), []
    for a, b in zip(known, known[1:]):
        gap = months_between(a, b)
        for k, m in enumerate(month_list(a, b)[1:-1], 1):
            out[m] = values[a] * (values[b] / values[a]) ** (k / gap)
            filled.append(m)
    return out, filled


def link(chain, months):
    """Chain detail to parent series at the detail series' first month, so each month's change comes from the most specific one."""
    levels = None
    for series in reversed(chain):                     # start from the broadest series and overwrite with more specific ones
        raw = read_series(series)
        if not raw:
            if levels is None:
                raise FileNotFoundError(f"{series} missing; run `fetch`")
            continue
        raw, _ = fill_gaps(raw, months)
        if levels is None:
            levels = raw
            continue
        first = min(m for m in raw if m in levels)
        scale = levels[first] / raw[first]
        levels.update({m: v * scale for m, v in raw.items() if m >= first})
    return levels


def categories(regional=False, last=None):
    """Month list and {category: np.array of price levels} on a common monthly grid from FIRST to the last month all share."""
    base_months = month_list(FIRST, last or dt.date.today().strftime("%Y-%m"))
    levels = {k: link(chain, base_months) for k, (_, chain) in CATALOG.items()}
    end = min(max(v) for v in levels.values())
    months = [m for m in base_months if m <= end]
    if regional:
        for key, series in PACIFIC.items():
            raw = read_series(series)
            if not raw or PACIFIC_FROM not in raw:
                continue
            raw, _ = fill_gaps(raw, months)
            nat = dict(levels[key])                     # national path to Dec 2017, then each month's Pacific change while
            prev = PACIFIC_FROM                         # BLS publishes it (some regional detail stopped), else the national one
            for m in months[months.index(PACIFIC_FROM) + 1:]:
                change = raw[m] / raw[prev] if m in raw and prev in raw else nat[m] / nat[prev]
                levels[key][m] = levels[key][prev] * change
                prev = m
    out = {}
    for k, v in levels.items():
        missing = [m for m in months if m not in v]
        if missing:
            raise ValueError(f"{k} has no level for {missing[:3]}")
        out[k] = np.array([v[m] for m in months])
    return months, out


# ---------------------------------------------------------------- the index
def lines_of(budget):
    out = []
    for line in budget["lines"]:
        kind = "fixed" if line.get("fixed") else "rate" if "rate" in line else "cap" if "cap" in line else "cpi"
        cat = line.get("category", line["key"])
        if kind in ("cpi", "cap") and cat not in CATALOG:
            raise KeyError(f"unknown category {cat!r} for {line['key']}")
        out.append(dict(line, kind=kind, category=cat))
    return out


def index(budget, months, levels, start, end=None):
    """Chained personal price index from `start` (=1.0) to `end`; returns (months, index, shares at start)."""
    i0 = months.index(start)
    i1 = months.index(end) + 1 if end else len(months)
    lines = lines_of(budget)
    amounts = np.array([float(l["monthly"]) for l in lines])
    n = i1 - i0
    rel = np.ones((n, len(lines)))                     # price of each line relative to start
    for j, l in enumerate(lines):
        if l["kind"] == "cpi":
            p = levels[l["category"]][i0:i1]
            rel[:, j] = p / p[0]
        elif l["kind"] == "rate":
            rel[:, j] = (1 + l["rate"]) ** (np.arange(n) / 12)
        elif l["kind"] == "cap":                       # yearly step: min(1 + cap, all-items CPI over the year), held between steps
            cpi = levels[CPI][i0:i1]
            level = 1.0
            for k in range(n):
                if k and k % 12 == 0:
                    level *= min(1 + l["cap"], cpi[k] / cpi[k - 12])
                rel[k, j] = level
    active = np.ones((n, len(lines)), bool)
    for j, l in enumerate(lines):
        if l.get("years_left") is not None:
            active[int(round(l["years_left"] * 12)):, j] = False
    cost = amounts * rel
    idx = np.ones(n)
    for k in range(1, n):
        a = active[k]
        if not a.any():
            idx[k] = idx[k - 1]
            continue
        idx[k] = idx[k - 1] * (cost[k, a].sum() / cost[k - 1, a].sum())
    return months[i0:i1], idx, dict(zip([l["key"] for l in lines], amounts / amounts.sum()))


def annual_rate(idx, months_elapsed=None):
    m = months_elapsed if months_elapsed is not None else len(idx) - 1
    return idx[-1] ** (12 / m) - 1 if m > 0 else 0.0


def cpi_budget():
    return {"name": "CPI-U", "lines": [{"key": "everything", "monthly": 1}]}


def line_rates(budget, months, levels, start, end=None):
    """Each line's own annual price change over the window and its share of the budget at the start."""
    _, _, shares = index(budget, months, levels, start, end)
    out = {}
    for l in budget["lines"]:
        _, own, _ = index({"lines": [dict(l, years_left=None)]}, months, levels, start, end)
        out[l["key"]] = dict(share=shares[l["key"]], rate=annual_rate(own))
    return out


# ---------------------------------------------------------------- reports
WINDOWS = [1, 3, 5, 10, 20, 30, 40]


def report(budget, regional=False, horizon_years=None):
    months, levels = categories(regional)
    last = months[-1]
    rows = []
    for y in WINDOWS:
        start = months[-1 - 12 * y]
        _, p, _ = index(budget, months, levels, start)
        _, c, _ = index(cpi_budget(), months, levels, start)
        rows.append(dict(years=y, start=start, end=last, personal=annual_rate(p), cpi=annual_rate(c),
                         gap=annual_rate(p) - annual_rate(c)))
    # every rolling window of `h` years in history: how often and how far personal inflation differs from CPI-U
    h = horizon_years or 10
    gaps = []
    for i in range(0, len(months) - 12 * h, 12):
        s, e = months[i], months[i + 12 * h]
        gaps.append((s, annual_rate(index(budget, months, levels, s, e)[1]) - annual_rate(index(cpi_budget(), months, levels, s, e)[1])))
    g = np.array([x[1] for x in gaps])
    return dict(last_month=last, regional=regional, windows=rows,
                rolling=dict(years=h, count=len(g), median_gap=float(np.median(g)), p10=float(np.percentile(g, 10)),
                             p90=float(np.percentile(g, 90)), min=min(gaps, key=lambda x: x[1]), max=max(gaps, key=lambda x: x[1])))


def export(path, decimals=4):
    """Compact category history for the public site: month list and each category's monthly change, plus labels and sources."""
    months, levels = categories(False)
    data = dict(first=months[0], last=months[-1],
                categories={k: dict(label=CATALOG[k][0], series=CATALOG[k][1],
                                    level=[round(float(v / levels[k][-1] * 100), decimals) for v in levels[k]])
                            for k in CATALOG},
                note="US city average CPI-U, not seasonally adjusted (BLS public data API). Detailed series start later "
                     "than their parents; earlier months follow the parent category. Missing months (October 2025) are interpolated.")
    Path(path).write_text(json.dumps(data, separators=(",", ":")))
    print(f"wrote {path}: {len(months)} months {months[0]}..{months[-1]}, {len(CATALOG)} categories")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch"); f.add_argument("--refresh", action="store_true"); f.add_argument("--national-only", action="store_true")
    r = sub.add_parser("report"); r.add_argument("budget"); r.add_argument("--regional", action="store_true"); r.add_argument("--out")
    e = sub.add_parser("export"); e.add_argument("out")
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch(a.refresh, not a.national_only)
    elif a.cmd == "report":
        budget = json.loads(Path(a.budget).read_text())
        res = report(budget, a.regional)
        print(f"{budget.get('name', a.budget)} vs {'CPI (Pacific change from 2018)' if a.regional else 'CPI-U'}, through {res['last_month']}")
        for w in res["windows"]:
            print(f"  last {w['years']:>2} yrs (from {w['start']}): personal {w['personal']:6.2%}  {'CPI' if a.regional else 'CPI-U'} "
                  f"{w['cpi']:6.2%}  gap {w['gap']:+.2%}")
        ro = res["rolling"]
        print(f"  every {ro['years']}-yr window since {FIRST[:4]} ({ro['count']}): median gap {ro['median_gap']:+.2%}, "
              f"10th-90th {ro['p10']:+.2%} to {ro['p90']:+.2%}")
        if a.out:
            Path(a.out).write_text(json.dumps(res, indent=1, default=str))
    else:
        export(a.out)


if __name__ == "__main__":
    main()
