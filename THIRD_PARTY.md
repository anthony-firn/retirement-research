# Third-party data and components

The Apache-2.0 license covers this project's own code and documentation. It does not cover the data the scripts download,
and no downloaded data is committed here. Each source is downloaded from the agency that publishes it. Terms checked
2026-12-19.

| Source | Where the scripts get it | Used by | Terms |
| --- | --- | --- | --- |
| BLS Consumer Price Index (CPI-U, not seasonally adjusted: US city average categories, Pacific region, regional and metro rents) | BLS public data API, version 1 (api.bls.gov) | `personal_inflation.py`, `housing.py`, `deflator_study.py` | Public domain; please cite the Bureau of Labor Statistics ([copyright information](https://www.bls.gov/opub/copyright-information.htm)) |
| FHFA House Price Index; Monthly Interest Rate Survey (only to set the mortgage-rate spread, a constant in the code) | fhfa.gov | `housing.py` | Public domain. Services that use FHFA data must show: "This product uses FHFA data but is neither endorsed nor certified by FHFA." ([policy](https://www.fhfa.gov/about/fhfa-policies/website-privacy-policy)) |
| Census ACS 2020-2024 5-year summary files | census.gov | `housing.py` | Public data; the Census API metadata licenses the ACS tables under CC0 |
| Federal Reserve Board H.15 (Treasury yields; source: U.S. Treasury) | federalreserve.gov Data Download Program | `housing.py` | Public domain unless otherwise indicated; cite the Board as the source ([policy](https://www.federalreserve.gov/disclaimer.htm)) |
| numpy | PyPI, not bundled | all scripts | BSD-3-Clause |
