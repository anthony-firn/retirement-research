# Retirement Research

Tools for retirement questions, built on public US government data downloaded from the agencies that publish it.

| Script | What it does | Data |
| --- | --- | --- |
| `printer/personal_inflation.py` | A price index for one household budget instead of the average basket | BLS CPI-U categories |
| `printer/housing.py` | Home prices, rents, property tax and interest rates for the US, the states and 410 metro areas | FHFA House Price Index, BLS CPI-U rents and all items, Census ACS, Federal Reserve H.15 |
| `printer/rent_vs_buy.py` | Buying a home against renting and investing the difference, through a place's own history | the exports of the two scripts above |
| `printer/deflator_study.py` | Real-return metrics under CPI-U or a personal index, and the CPI category export | BLS CPI-U categories |

The website's [inflation lab](https://www.evolvetech.dev/play/retirement/frontier/) and
[rent-or-buy planner](https://www.evolvetech.dev/play/retirement/rent-vs-buy/) use these exports.

## Run

Python 3.11 or later:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python3 -m unittest discover -s printer -p 'test_*.py'   # synthetic checks, no downloads
python3 printer/personal_inflation.py fetch               # BLS series into lab/cpi/
python3 printer/housing.py fetch                          # FHFA, Census, H.15 and BLS into lab/housing/
```

BLS series come from the BLS public data API without a key, which allows 25 series and 10 years per request and 25
requests a day. The scripts batch and page their requests: a first download takes about 9 requests for
`personal_inflation.py` and 12 for `housing.py`, and a refresh a few. Downloads stay in `lab/` and are not committed.
Sources and their terms are in [THIRD_PARTY.md](THIRD_PARTY.md).

## Withdrawn results

On 2026-12-27 the portfolio research was withdrawn from this repository: the withdrawal-strategy simulations, portfolio
searches and findings, the local planning app built on them, and the scripts that fetched data from testfol.io. Those
results were computed from fund histories supplied by testfol.io, whose terms allow its data for personal research only.
They will come back when they are rebuilt on data that may be shared openly.

Research only, not financial, tax or legal advice. Code and documentation are under the [Apache License 2.0](LICENSE).
