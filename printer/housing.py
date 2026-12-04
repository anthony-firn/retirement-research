"""Local housing history for the rent-or-buy planner, from public data.

  python3 printer/housing.py fetch                 # download sources into lab/housing/ (gitignored)
  python3 printer/housing.py show Denver           # today's levels and history for places whose name contains the text
  python3 printer/housing.py export OUT.json       # compact data for the website planner

Places: the US, the 50 states and DC, and FHFA's 410 metro areas (the 11 largest split into metropolitan divisions). Each gets
  * home prices: FHFA House Price Index, all transactions, quarterly from 1975 or later, spread evenly over each quarter's months;
  * rents: BLS CPI rent of primary residence. Each month's change comes from the most specific series that has it: the metro's
    own (published for about 25 large metros, some only for part of the time), then its Census region (from 1978), then the US;
  * today's levels: Census ACS 2020-2024 5-year medians carried to the latest month by the place's own price and rent indexes:
    owner home value (B25077); rent for a 3-bedroom home as a newcomer would pay it (B25031 gross rent, times the place's
    ratio of rent paid by households that moved in since 2021 to all renters' rent, B25113, since long-time tenants pay
    less, times the contract-to-gross ratio, B25058 / B25064, so utilities are left out on both sides); property tax rate =
    median tax / median value for owners with a mortgage (B25103 / B25097).
Plus the Freddie Mac 30-year fixed mortgage rate (monthly mean of the weekly survey) and the 10-year breakeven inflation rate.
All sources are US government works except Freddie Mac's survey, which is used with attribution.
"""
import argparse
import csv
import datetime as dt
import json
import sys
import urllib.request
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import personal_inflation as pi  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "lab/housing"
FHFA = "https://www.fhfa.gov/hpi/download/monthly/hpi_master.csv"
ACS = "https://www2.census.gov/programs-surveys/acs/summary_file/2024/table-based-SF/data/5YRData/acsdt5y2024-{}.dat"
ACS_YEARS = range(2020, 2025)           # the 5-year sample, in 2024 dollars
ACS_FIELDS = {                           # our name: (table, column)
    "pop": ("b01003", "B01003_E001"), "value": ("b25077", "B25077_E001"), "value_mortgaged": ("b25097", "B25097_E002"),
    "tax_mortgaged": ("b25103", "B25103_E002"), "rent3_gross": ("b25031", "B25031_E005"),
    "rent_contract": ("b25058", "B25058_E001"), "rent_gross": ("b25064", "B25064_E001"),
    "rent_recent": ("b25113", "B25113_E002"),       # median gross rent of households that moved in 2021 or later
}
RENT_US = "CUUR0000SEHA"
REGION_RENT = {"Northeast": "CUUR0100SEHA", "Midwest": "CUUR0200SEHA", "South": "CUUR0300SEHA", "West": "CUUR0400SEHA"}
METRO_RENT = {   # CBSA: BLS rent series, most specific first (A codes: FRED, area codes before 2018; S codes: BLS API)
    "35620": ["CUURA101SEHA"], "37980": ["CUURA102SEHA"], "14460": ["CUURA103SEHA"], "16980": ["CUURA207SEHA"],
    "19820": ["CUURA208SEHA"], "17410": ["CUURA210SEHA"], "10420": ["CUURA210SEHA"], "19100": ["CUURA316SEHA"],
    "26420": ["CUURA318SEHA"], "12060": ["CUURA319SEHA"], "33100": ["CUURA320SEHA"], "41860": ["CUURA422SEHA"],
    "41940": ["CUURA422SEHA"], "42660": ["CUURA423SEHA"], "31080": ["CUURS49ASEHA", "CUURA421SEHA"],
    "40140": ["CUURS49CSEHA", "CUURA421SEHA"], "41740": ["CUURS49ESEHA"], "47900": ["CUURS35ASEHA", "CUURA311SEHA"],
    "12580": ["CUURS35ESEHA", "CUURA311SEHA"], "45300": ["CUURS35DSEHA"], "33460": ["CUURS24ASEHA"],
    "41180": ["CUURS24BSEHA"], "38060": ["CUURS48ASEHA"], "19740": ["CUURS48BSEHA"], "46520": ["CUURS49FSEHA"],
    "11260": ["CUURS49GSEHA"],
}
REGIONS = {
    "Northeast": "CT ME MA NH RI VT NJ NY PA", "Midwest": "IL IN MI OH WI IA KS MN MO NE ND SD",
    "South": "DE DC FL GA MD NC SC VA WV AL KY MS TN AR LA OK TX", "West": "AZ CO ID MT NV NM UT WY AK CA HI OR WA",
}
REGION_OF = {st: r for r, sts in REGIONS.items() for st in sts.split()}
FIPS = dict(zip(
    "01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 "
    "45 46 47 48 49 50 51 53 54 55 56".split(),
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI "
    "SC SD TN TX UT VT VA WA WV WI WY".split()))
FIRST_RENT = "1974-12"
# Where assessments are capped, today's owners pay less than a new buyer will, so the median tax understates a purchase.
# California: 1% of the purchase price (Proposition 13) plus typical voter-approved levies; its assessed value then grows
# by at most 2% a year, which the planner applies by default there.
NEW_BUYER_TAX = {"CA": 0.011}
ASSESSMENT_CAP = {"CA": 0.02}


# ---------------------------------------------------------------- downloads
def _save_fred(series, path):
    body = pi._get(pi.FRED.format(series))
    if not body.startswith(b"observation_date"):
        raise OSError(f"FRED did not return {series}")
    path.write_bytes(body)


def fetch(refresh=False):
    CACHE.mkdir(parents=True, exist_ok=True)
    fresh = lambda p: p.exists() and not refresh  # noqa: E731
    if not fresh(CACHE / "hpi_master.csv"):
        (CACHE / "hpi_master.csv").write_bytes(pi._get(FHFA))
        print("fetched FHFA house price index")
    if not fresh(CACHE / "acs2024.csv"):
        rows = {}
        for name, (table, column) in ACS_FIELDS.items():
            with urllib.request.urlopen(urllib.request.Request(ACS.format(table), headers={"User-Agent": "curl/8.5.0"}),
                                        timeout=600) as f:
                header = f.readline().decode().strip().split("|")
                col = header.index(column)
                for line in f:
                    parts = line.decode().rstrip("\n").split("|")
                    geo = parts[0]
                    if geo == "0100000US" or geo.startswith(("0400000US", "310M", "314M")):
                        rows.setdefault(geo, {})[name] = parts[col]
            print("fetched ACS", table)
        with open(CACHE / "acs2024.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["geo", *ACS_FIELDS])
            w.writerows([geo, *(r.get(k, "") for k in ACS_FIELDS)] for geo, r in sorted(rows.items()))
    fred = [RENT_US, *REGION_RENT.values(), "MORTGAGE30US", "T10YIE",
            *sorted({s for chain in METRO_RENT.values() for s in chain if s.startswith("CUURA")})]
    for s in fred:
        if not fresh(CACHE / f"{s}.csv"):
            _save_fred(s, CACHE / f"{s}.csv")
            print("fetched", s)
    bls = sorted({s for chain in METRO_RENT.values() for s in chain if s.startswith("CUURS")})
    missing = [s for s in bls if not fresh(CACHE / f"{s}.csv")]
    if missing:
        rows = pi._bls_rows(missing, FIRST_RENT[:4])
        for s in missing:
            with open(CACHE / f"{s}.csv", "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["observation_date", s])
                w.writerows((m + "-01", v) for m, v in sorted(rows.get(s, {}).items()))
            print("fetched", s, "from BLS", len(rows.get(s, {})), "months")


def read(series):
    path = CACHE / f"{series}.csv"
    with open(path, newline="") as f:
        return {r[0][:7]: float(r[1]) for r in list(csv.reader(f))[1:] if len(r) == 2 and r[1] not in ("", ".")}


# ---------------------------------------------------------------- monthly paths
def splice(chain, months):
    """Levels on `months` where each month's change comes from the first series in the chain that has both months
    (series are filled geometrically inside their own range first). Unlike personal_inflation.link, a series that stops
    early hands over to the next one without a jump."""
    filled = [pi.fill_gaps(read(s))[0] for s in chain]
    out = [1.0]
    for prev, m in zip(months, months[1:]):
        change = next((f[m] / f[prev] for f in filled if m in f and prev in f), None)
        if change is None:
            raise ValueError(f"no rent change for {m} in {chain}")
        out.append(out[-1] * change)
    return np.array(out)


def hpi_monthly(quarters):
    """[(year, quarter, index)] -> (first month, monthly levels): each quarter's index sits at its last month and the months
    between (including quarters FHFA skipped) are filled geometrically."""
    points = {f"{y}-{q * 3:02d}": v for y, q, v in quarters}
    filled, _ = pi.fill_gaps(points)
    months = pi.month_list(min(points), max(points))
    return months[0], np.array([filled[m] for m in months])


def mortgage_rates():
    weekly = {}
    with open(CACHE / "MORTGAGE30US.csv", newline="") as f:
        for r in list(csv.reader(f))[1:]:
            if len(r) == 2 and r[1] not in ("", "."):
                weekly.setdefault(r[0][:7], []).append(float(r[1]))
    return {m: sum(v) / len(v) for m, v in sorted(weekly.items())}


def _acs():
    out = {}
    with open(CACHE / "acs2024.csv", newline="") as f:
        for r in csv.DictReader(f):
            vals = {}
            for k in ACS_FIELDS:
                try:
                    v = float(r[k])
                except ValueError:
                    v = None
                vals[k] = v if v is not None and v > 0 else None
            geo = r["geo"]
            if geo == "0100000US":
                key = "US"
            elif geo.startswith("0400000US"):
                key = FIPS.get(geo[-2:])
            elif geo.startswith("310M"):
                key = geo.split("US")[1]
            else:                                           # metropolitan division: CBSA (5) + division (5)
                code = geo.split("US")[1]
                key, vals["parent"] = code[5:], code[:5]
            if key:
                out[key] = vals
    return out


def places():
    """(places, rent paths): every place with ACS levels and FHFA history, with monthly home price and rent levels from its
    first month; rent paths are {chain key: monthly levels from FIRST_RENT}, shared by the places that use the same chain."""
    acs = _acs()
    cpi = pi.fill_gaps(pi.read_series("CPIAUCNS"))[0]
    hpi = {}
    with open(CACHE / "hpi_master.csv", newline="") as f:
        for r in csv.DictReader(f):
            if (r["hpi_type"], r["hpi_flavor"], r["frequency"]) != ("traditional", "all-transactions", "quarterly"):
                continue
            if r["level"] == "MSA" or r["level"] == "State" or r["place_id"] == "USA":
                hpi.setdefault((r["level"], r["place_id"], r["place_name"]), []).append(
                    (int(r["yr"]), int(r["period"]), float(r["index_nsa"])))
    last = min(max(f"{y}-{q * 3:02d}" for y, q, _ in v) for v in hpi.values())
    rent_last = min(max(read(s)) for s in [RENT_US, *REGION_RENT.values()])
    end = min(last, rent_last, max(cpi))
    rent_months = pi.month_list(FIRST_RENT, end)
    rent_cache = {}

    def rent_path(chain):
        if tuple(chain) not in rent_cache:
            rent_cache[tuple(chain)] = splice(chain, rent_months)
        return rent_cache[tuple(chain)]

    out = []
    for (level, pid, name), quarters in sorted(hpi.items(), key=lambda kv: kv[0][2]):
        key = "US" if pid == "USA" else pid
        a = acs.get(key)
        if not a or not a["value"] or not (a["rent3_gross"] or a["rent_gross"]):
            continue
        kind = "us" if key == "US" else "state" if level == "State" else "metro"
        st = key if kind == "state" else name.split(", ")[-1].split()[0].split("-")[0] if kind == "metro" else None
        region = REGION_OF.get(st) if st else None
        cbsa = a.get("parent") or key
        chain = [*METRO_RENT.get(cbsa, []), *([REGION_RENT[region]] if region else []), RENT_US]
        first, home = hpi_monthly(quarters)
        months = pi.month_list(first, end)
        home = home[: len(months)]
        rent_all = rent_path(chain)
        rent = rent_all[rent_months.index(first): rent_months.index(end) + 1] if first >= FIRST_RENT else None
        if rent is None:
            continue

        def to_now(levels, mm):                     # ACS 5-year dollars (each year's answer inflated to 2024) -> latest month
            idx = dict(zip(mm, levels))
            ratios = []
            for y in ACS_YEARS:
                ys = [idx[f"{y}-{m:02d}"] for m in range(1, 13) if f"{y}-{m:02d}" in idx]
                cs = [cpi[f"{y}-{m:02d}"] for m in range(1, 13)]
                c24 = np.mean([cpi[f"2024-{m:02d}"] for m in range(1, 13)])
                ratios.append(np.mean(ys) / levels[-1] * c24 / np.mean(cs))
            return 1 / np.mean(ratios)

        rent3 = a["rent3_gross"] or a["rent_gross"]
        contract = a["rent_contract"] / a["rent_gross"] if a["rent_contract"] and a["rent_gross"] else 0.87
        newcomer = a["rent_recent"] / a["rent_gross"] if a["rent_recent"] and a["rent_gross"] else 1.0
        tax = a["tax_mortgaged"] / a["value_mortgaged"] if a["tax_mortgaged"] and a["value_mortgaged"] else None
        out.append(dict(
            id=key, name=name.replace(" (MSAD)", ""), kind=kind, state=st, region=region, pop=int(a["pop"] or 0),
            division=bool(a.get("parent")), rent_from="metro" if cbsa in METRO_RENT else "region" if region else "US",
            rent_series=chain[0], rent_key="+".join(chain), cap=ASSESSMENT_CAP.get(st),
            first=first, last=end, home=home, rent=rent,
            price_now=a["value"] * to_now(home, months), rent_now=rent3 * contract * newcomer * to_now(rent, months),
            tax_rate=max(min(max(tax, 0.001), 0.04), NEW_BUYER_TAX.get(st, 0)) if tax else NEW_BUYER_TAX.get(st),
        ))
    us_tax = next(p["tax_rate"] for p in out if p["id"] == "US")
    for p in out:
        p["tax_rate"] = p["tax_rate"] or us_tax
    rents = {"+".join(chain): path[: rent_months.index(end) + 1] for chain, path in rent_cache.items()}
    return out, rents


def today():
    def latest(series):
        with open(CACHE / f"{series}.csv", newline="") as f:
            return [r for r in csv.reader(f) if len(r) == 2 and r[1] not in ("", ".")][-1]
    (rate_date, rate), (be_date, be) = latest("MORTGAGE30US"), latest("T10YIE")
    return dict(mortgage_rate=float(rate), mortgage_date=rate_date, inflation=float(be), inflation_date=be_date)


# ---------------------------------------------------------------- export for the site
def _bp(levels):
    """Levels -> changes between them in hundredths of a percent (ints); the site and the engine read these back."""
    return [round((b / a - 1) * 1e4) for a, b in zip(levels, levels[1:])]


def export(path):
    ps, rents = places()
    rates = mortgage_rates()
    data = dict(
        built=dt.date.today().isoformat(),
        notes=[
            "Home prices: FHFA House Price Index (all transactions, quarterly, not seasonally adjusted), spread evenly over each "
            "quarter's months. Rents: BLS CPI-U rent of primary residence for the metro where BLS publishes one, else the "
            "Census region (from 1978), else the US.",
            "Today's levels: Census ACS 2020-2024 5-year medians carried to the latest month by each place's own price and rent "
            "indexes. Rent is the median for a 3-bedroom home, scaled to what households that moved in since 2021 pay, without "
            "utilities; property tax is the median tax over the median "
            "value for owners with a mortgage.",
            "Mortgage rates: Freddie Mac Primary Mortgage Market Survey, 30-year fixed (monthly mean). Expected inflation: "
            "10-year breakeven (Federal Reserve Bank of St. Louis). Changes are in hundredths of a percent: home prices per "
            "quarter (each quarter's change is spread evenly over its months), rents per month.",
        ],
        today=today(),
        mortgage=dict(first=min(rates), rate=[round(v, 2) for _, v in sorted(rates.items())]),
        places=[dict(
            id=p["id"], name=p["name"], kind=p["kind"], state=p["state"], pop=p["pop"],
            price=int(round(p["price_now"], -3)), rent=int(round(p["rent_now"], -1)), tax=round(p["tax_rate"], 4),
            rent_from=p["rent_from"], rent_key=p["rent_key"], cap=p["cap"], first=p["first"], home=_bp(p["home"][::3]),
        ) for p in ps],
        rents=dict(first=FIRST_RENT, change={k: _bp(v) for k, v in rents.items() if any(p["rent_key"] == k for p in ps)}),
        last=ps[0]["last"],
    )
    Path(path).write_text(json.dumps(data, separators=(",", ":")))
    print(f"wrote {path}: {len(ps)} places, {Path(path).stat().st_size // 1024} kB")


def show(text):
    for p in places()[0]:
        if text.lower() in p["name"].lower():
            n = len(p["home"]) - 1
            print(f"{p['name']} [{p['kind']} {p['id']}] pop {p['pop']:,}: price ${p['price_now']:,.0f} rent ${p['rent_now']:,.0f} "
                  f"tax {p['tax_rate']:.2%} price/rent {p['price_now'] / p['rent_now'] / 12:.1f}x; {p['first']}..{p['last']} "
                  f"home {p['home'][-1] / p['home'][0]:.2f}x ({(p['home'][-1] / p['home'][0]) ** (12 / n) - 1:.2%}/yr) "
                  f"rent {(p['rent'][-1] / p['rent'][0]) ** (12 / n) - 1:.2%}/yr via {p['rent_from']} {p['rent_series']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--refresh", action="store_true")
    sub.add_parser("show").add_argument("text")
    sub.add_parser("export").add_argument("out")
    a = ap.parse_args()
    {"fetch": lambda: fetch(a.refresh), "show": lambda: show(a.text), "export": lambda: export(a.out)}[a.cmd]()
