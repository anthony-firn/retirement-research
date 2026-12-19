"""Rent or buy: a home purchase against renting and investing the difference, run through a place's own history.

Each month, from the purchase:
  * the buyer has paid the down payment and closing costs and borrowed the rest at a fixed rate. They pay the mortgage
    (plus PMI while a loan that started above 80% of the price is above 78% of it), property tax on the assessed value
    (the market value, or where assessments are capped a base that grows by at most `cap` a year and never exceeds the
    market value), insurance and upkeep as shares of the home's value, and HOA dues that follow CPI-U;
  * the renter pays rent that follows the place's rent index, and invested what the buyer paid up front;
  * whoever spends less that month invests the difference, so both spend the same; investments earn the chosen investment's
    return less a yearly tax cost: 3-month Treasury bills, a 10-year Treasury bond modeled from yields (both from the
    Federal Reserve's H.15 history), or a steady real return the user picks (an assumption, not history);
  * when the going mortgage rate falls a full point below the loan's, the buyer refinances the balance for the rest of the
    term, adding 1% of it in costs to the loan;
  * at the end of each year the buyer's wealth is the home's value after selling costs, less the loan balance, plus
    their investments. Gains on the home are assumed to fit the federal exclusion; mortgage interest is not deducted.

Two ways to run it:
  from_today  today's price, rent and mortgage rate run through every historical window of the place's real (after CPI-U)
              home-price and rent changes and the investment's real returns, plus an assumed inflation rate; the going
              mortgage rate moves in proportion to the window's. The result is the share of windows in which the buyer
              ends ahead, by years stayed.
  history     one actual purchase month: that month's price and rent (today's scaled back by the place's indexes) and that
              month's modeled mortgage rate (10-year Treasury yield plus a fixed spread), then what actually happened.
Money is in today's dollars.

Inputs are the website's two data files (housing.py export, deflator_study.py export-site), so the browser and this
reference read identical numbers.

  python3 printer/rent_vs_buy.py report HOUSING.json FRONTIER.json PLACE    # summary for places whose name contains PLACE
  python3 printer/rent_vs_buy.py fixture HOUSING.json FRONTIER.json OUT     # expected values for the site's JS test
"""
import argparse
import json
from pathlib import Path

DEFAULTS = dict(down=0.20, closing=0.03, selling=0.06, insurance=0.005, upkeep=0.01, hoa=0.0, pmi=0.005, term=30,
                drag=0.005, inflation=None, portfolio="10-year Treasuries", real=0.04, refi=True)
# Where the renter's savings go: the H.15-based histories in the housing data, or STEADY (o["real"] a year after CPI-U).
INVEST = {"T-bills": "bills", "10-year Treasuries": "bonds"}
STEADY = "Steady return"
REFI_GAP, REFI_COST = 0.01, 0.01
MAX_YEARS = 30


def month_index(first, month):
    return (int(month[:4]) - int(first[:4])) * 12 + int(month[5:7]) - int(first[5:7])


def add_months(month, n):
    t = int(month[:4]) * 12 + int(month[5:7]) - 1 + n
    return f"{t // 12}-{t % 12 + 1:02d}"


def levels(changes_bp):
    out = [1.0]
    for c in changes_bp:
        out.append(out[-1] * (1 + c / 1e4))
    return out


def quarterly_levels(changes_bp):
    """Quarter-to-quarter changes -> monthly levels, each quarter's change spread evenly over its three months."""
    out = [1.0]
    for c in changes_bp:
        q = 1 + c / 1e4
        base = out[-1]
        out += [base * q ** (1 / 3), base * q ** (2 / 3), base * q]
    return out


def series(housing, frontier, place, portfolio, real=DEFAULTS["real"]):
    """Monthly arrays on the months shared by the place, CPI-U, the investment and the mortgage-rate history:
    months, home and rent levels, CPI-U levels, ret[k] = investment return from month k to k + 1, mortgage rate (%).
    portfolio is a key of INVEST or STEADY (then ret earns `real` a year above CPI-U)."""
    inv = housing["invest"]
    port = dict(first=inv["first"], r=inv["bills"] if portfolio == STEADY else inv[INVEST[portfolio]])
    cpi_first = frontier["categories_first_change"]
    cpi_change = frontier["categories"]["everything"]["change"]
    port_last = add_months(port["first"], len(port["r"]) - 1)
    rate_last = add_months(housing["mortgage"]["first"], len(housing["mortgage"]["rate"]) - 1)
    first = max(place["first"], add_months(port["first"], -1), housing["mortgage"]["first"], add_months(cpi_first, -1))
    last = min(housing["last"], port_last, rate_last, add_months(cpi_first, len(cpi_change) - 1))
    n = month_index(first, last)
    off = month_index(place["first"], first)
    home = quarterly_levels(place["home"])[off: off + n + 1]
    roff = month_index(housing["rents"]["first"], first)
    rent = levels(housing["rents"]["change"][place["rent_key"]])[roff: roff + n + 1]
    cpi, ret = [1.0], []
    for k in range(n):
        m = add_months(first, k + 1)
        step = 1 + cpi_change[month_index(cpi_first, m)]
        cpi.append(cpi[-1] * step)
        ret.append((1 + real) ** (1 / 12) * step - 1 if portfolio == STEADY else port["r"][month_index(port["first"], m)])
    rate = [housing["mortgage"]["rate"][month_index(housing["mortgage"]["first"], add_months(first, k))] for k in range(n + 1)]
    return dict(first=first, last=last, home=home, rent=rent, cpi=cpi, ret=ret, rate=rate)


def payment(loan, annual_rate, months):
    r = annual_rate / 12
    if loan <= 0:
        return 0.0
    return loan / months if r == 0 else loan * r / (1 - (1 + r) ** -months)


def first_month(o, price, rent, rate):
    """The first month's costs: mortgage, PMI, tax, insurance and upkeep, HOA, and the rent."""
    loan = price * (1 - o["down"])
    return dict(mortgage=payment(loan, rate, o["term"] * 12), pmi=o["pmi"] * loan / 12 if loan > 0.8 * price + 1e-9 else 0.0,
                tax=o["tax"] * price / 12, insurance_upkeep=(o["insurance"] + o["upkeep"]) * price / 12, hoa=o["hoa"], rent=rent)


def simulate(o, price, rent, rate, home, rentp, cpi, ret, years, going=None):
    """Buyer and renter wealth at the end of each year, in purchase-month dollars (divided by the cpi path).
    home, rentp, cpi: levels relative to the purchase month (index 0 = 1); ret[k]: return from month k to k + 1;
    going[k]: the mortgage rate on offer in month k (for refinancing)."""
    loan = price * (1 - o["down"])
    n = o["term"] * 12
    pay = payment(loan, rate, n)
    pmi_on = loan > 0.8 * price + 1e-9
    bal, wb, wr, base = loan, 0.0, price * (o["down"] + o["closing"]), price
    cap = o.get("cap")
    out = []
    for k in range(years * 12):
        if o["refi"] and going and 0 < k < n and bal > 0 and going[k] <= rate - REFI_GAP:
            bal *= 1 + REFI_COST
            rate = going[k]
            pay = payment(bal, rate, n - k)
        value = price * home[k]
        if cap and k and k % 12 == 0:
            base *= min(1 + cap, cpi[k] / cpi[k - 12])
        assessed = min(base, value) if cap else value
        own = (pay if k < n else 0.0) + o["tax"] * assessed / 12 + (o["insurance"] + o["upkeep"]) * value / 12 \
            + o["hoa"] * cpi[k] + (o["pmi"] * loan / 12 if pmi_on and bal > 0.78 * price else 0.0)
        rent_k = rent * rentp[k]
        if own > rent_k:
            wr += own - rent_k
        else:
            wb += rent_k - own
        grow = 1 + ret[k] - o["drag"] / 12
        wb *= grow
        wr *= grow
        if k < n:
            bal = max(0.0, bal * (1 + rate / 12) - pay)
        if (k + 1) % 12 == 0:
            out.append(((price * home[k + 1] * (1 - o["selling"]) - bal + wb) / cpi[k + 1], wr / cpi[k + 1]))
    return out


def quantile(sorted_values, q):
    if not sorted_values:
        return None
    x = q * (len(sorted_values) - 1)
    lo = int(x)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (x - lo)


def from_today(o, price, rent, s, step=1, max_years=MAX_YEARS):
    """Today's price, rent and o['rate'] through each historical window (starting every `step` months) of real changes plus
    o['inflation']. Returns per year stayed: windows, share where the buyer is ahead, and the buyer's lead (median, 10th,
    90th percentile) in today's dollars."""
    g = (1 + o["inflation"]) ** (1 / 12)
    n = len(s["home"]) - 1
    leads = [[] for _ in range(max_years)]
    for start in range(0, n - 11, step):
        years = min(max_years, (n - start) // 12)
        h0, r0, c0 = s["home"][start], s["rent"][start], s["cpi"][start]
        home, rentp, cpi, ret, going = [], [], [], [], []
        for k in range(years * 12 + 1):
            going.append(o["rate"] * s["rate"][start + k] / s["rate"][start])
            c = s["cpi"][start + k] / c0
            infl = g ** k
            home.append(s["home"][start + k] / h0 / c * infl)
            rentp.append(s["rent"][start + k] / r0 / c * infl)
            cpi.append(infl)
            if k < years * 12:
                step_cpi = s["cpi"][start + k + 1] / s["cpi"][start + k]
                ret.append((1 + s["ret"][start + k]) / step_cpi * g - 1)
        for y, (b, w) in enumerate(simulate(o, price, rent, o["rate"], home, rentp, cpi, ret, years, going)):
            leads[y].append(b - w)
    out = []
    for y, xs in enumerate(leads, 1):
        xs = sorted(xs)
        out.append(dict(years=y, windows=len(xs), ahead=sum(1 for x in xs if x > 0) / len(xs) if xs else None,
                        median=quantile(xs, 0.5), p10=quantile(xs, 0.1), p90=quantile(xs, 0.9)))
    return out


def history(o, price, rent, s, start):
    """Buying in month `start` (index into the series) at that month's price, rent and mortgage rate; today's dollars."""
    n = len(s["home"]) - 1
    years = min(MAX_YEARS, (n - start) // 12)
    h0, r0, c0 = s["home"][start], s["rent"][start], s["cpi"][start]
    p0 = price * h0 / s["home"][n]
    rent0 = rent * r0 / s["rent"][n]
    o = dict(o, hoa=o["hoa"] * c0 / s["cpi"][n])
    home = [s["home"][start + k] / h0 for k in range(years * 12 + 1)]
    rentp = [s["rent"][start + k] / r0 for k in range(years * 12 + 1)]
    cpi = [s["cpi"][start + k] / c0 for k in range(years * 12 + 1)]
    ret = s["ret"][start: start + years * 12]
    scale = s["cpi"][n] / c0                       # purchase-month dollars -> today's
    going = [s["rate"][start + k] / 100 for k in range(years * 12 + 1)]
    rows = simulate(o, p0, rent0, s["rate"][start] / 100, home, rentp, cpi, ret, years, going)
    return dict(price=p0 * scale, rent=rent0 * scale, rate=s["rate"][start] / 100,
                years=[dict(years=y, buyer=b * scale, renter=w * scale) for y, (b, w) in enumerate(rows, 1)])


def price_to_rent(price, rent, s):
    """Price-to-rent ratio now, and in every month of the place's history (today's ratio scaled by the two indexes)."""
    n = len(s["home"]) - 1
    now = price / (12 * rent)
    return now, [now * (s["home"][k] / s["home"][n]) / (s["rent"][k] / s["rent"][n]) for k in range(n + 1)]


def options(housing, place, **overrides):
    o = dict(DEFAULTS, tax=place["tax"], cap=place["cap"], rate=housing["today"]["mortgage_rate"] / 100,
             inflation=housing["today"]["inflation"] / 100)
    o.update(overrides)
    return o


def odds(place, s, o, years, step=12):
    """Share of windows (yearly starts) in which buying today at the place's own price and rent is ahead after `years`;
    s is the place's series()."""
    row = from_today(dict(o, tax=place["tax"], cap=place["cap"]), place["price"], place["rent"], s, step, years)[years - 1]
    return row["ahead"], row["windows"]


# ---------------------------------------------------------------- CLI
def _load(h, f):
    return json.loads(Path(h).read_text()), json.loads(Path(f).read_text())


def report(hpath, fpath, text):
    housing, frontier = _load(hpath, fpath)
    for place in housing["places"]:
        if text.lower() not in place["name"].lower():
            continue
        o = options(housing, place)
        s = series(housing, frontier, place, o["portfolio"], o["real"])
        now, hist = price_to_rent(place["price"], place["rent"], s)
        costs = first_month(o, place["price"], place["rent"], o["rate"])
        print(f"{place['name']}: price ${place['price']:,} rent ${place['rent']:,} tax {place['tax']:.2%}; price-to-rent "
              f"{now:.1f}x (history median {sorted(hist)[len(hist) // 2]:.1f}x, {s['first']}..{s['last']}); first month "
              f"own ${sum(v for k, v in costs.items() if k != 'rent'):,.0f} vs rent ${costs['rent']:,.0f}")
        for row in from_today(o, place["price"], place["rent"], s):
            if row["years"] in (1, 3, 5, 7, 10, 15, 20, 30) and row["windows"]:
                print(f"  stay {row['years']:2d}y: buyer ahead in {row['ahead']:.0%} of {row['windows']} windows; lead median "
                      f"${row['median']:,.0f} (10th ${row['p10']:,.0f}, 90th ${row['p90']:,.0f})")


FIXTURE_PLACES = ["US", "19740", "CA"]      # the US, Denver, California (exercises the assessment cap)


def fixture(hpath, fpath, out):
    housing, frontier = _load(hpath, fpath)
    by_id = {p["id"]: p for p in housing["places"]}
    result = dict(places={})
    for pid in FIXTURE_PLACES:
        place = by_id[pid]
        o = options(housing, place, down=0.1, hoa=150.0)
        s = series(housing, frontier, place, o["portfolio"], o["real"])
        now, hist = price_to_rent(place["price"], place["rent"], s)
        start = month_index(s["first"], "1990-01")
        result["places"][pid] = dict(
            options=o, first=s["first"], last=s["last"], cpi_end=s["cpi"][-1], home_end=s["home"][-1], rent_end=s["rent"][-1],
            first_month=first_month(o, place["price"], place["rent"], o["rate"]),
            price_to_rent=[now, hist[0], hist[len(hist) // 2]],
            from_today=from_today(o, place["price"], place["rent"], s),
            history=history(o, place["price"], place["rent"], s, start),
            odds=odds(place, s, dict(o, down=0.2), 10))
        if pid == "US":
            cash = series(housing, frontier, place, "T-bills")
            result["places"][pid]["from_today_cash"] = from_today(dict(o, portfolio="T-bills"), place["price"],
                                                                  place["rent"], cash)
            steady = series(housing, frontier, place, STEADY, 0.03)
            result["places"][pid]["from_today_steady"] = from_today(dict(o, portfolio=STEADY, real=0.03), place["price"],
                                                                    place["rent"], steady)
    Path(out).write_text(json.dumps(result, indent=1))
    print("wrote", out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("report", "fixture"):
        c = sub.add_parser(name)
        c.add_argument("housing")
        c.add_argument("frontier")
        c.add_argument("arg")
    a = ap.parse_args()
    (report if a.cmd == "report" else fixture)(a.housing, a.frontier, a.arg)
