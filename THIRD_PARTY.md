# Third-party components and data

The root Apache-2.0 license covers original project code and documentation. It does not relicense third-party inputs.

| Component | Status / notice |
| --- | --- |
| uPlot | MIT; retain `printer/app/static/vendor/uPlot.LICENSE` in redistributed packages |
| Capacitor | MIT; installed through the pinned npm lockfile; retain dependency license notices in releases |
| Python and npm dependencies | Their respective upstream licenses apply; use package metadata and a release dependency inventory |
| testfol.io histories and backtest results | Not redistributable (see below). The raw caches `lab/hist_long.json` and `results/testfol_mp21.json` are gitignored and were removed from the tree in December 2026; build them locally for personal research |
| Yahoo, French, FRED, index and other sourced inputs | Track rights per dataset/provider; code licensing does not grant data rights. Yahoo Finance and the Ken French Data Library forbid redistribution (see below) |
| US government data used by the website exports (`printer/housing.py`, `printer/deflator_study.py`) | Public domain; cite the agency (see below) |
| App icon PNGs | Original project artwork, included under the root license |

The native package copies the uPlot notice alongside its chart library. It bundles the reviewed public documentation allowlist,
not raw market datasets, personal conversations, `private/`, or Python-side historical caches.
The backend's data use and any public delivery of numerical datasets still need a provider-by-provider rights review.

## Data terms, checked 2026-12-19

**testfol.io** ([Terms of Service](https://testfol.io/terms)): "Information and outputs generated through the Site are provided
for personal or internal business research use only. You may not: redistribute, resell, sublicense, or commercially exploit Site
data, provide Site outputs as part of another product or service, use Site data to create competing databases or analytics
platforms. Exported data may only be used for personal research unless otherwise permitted by us in writing." Its histories and
the series built from them are therefore not committed or exported for the website. Results files from before December 2026 still
quote summary figures from testfol.io backtests (CAGR, drawdown, Sharpe); whether those may stay public is an open question.

**Freddie Mac PMMS**: the website's rent-or-buy planner no longer uses it. Freddie Mac's [terms](https://www.freddiemac.com/terms)
say "You may not redistribute Data, publish Data ... without a separate written agreement or license from Freddie Mac" and forbid
automated retrieval without written authorization; its PMMS documents say "Alteration of this document or its content is strictly
prohibited". The planner's monthly averages fetched by script did not clearly fit the narrow website licence for automatically updated
data in its [content policy](https://www.freddiemac.com/terms/linking).

**Federal Reserve Board, H.15** (Treasury bill, constant-maturity and inflation-indexed yields; "Source: U.S. Treasury"), used for
the planner's interest rates, investments and expected inflation ([policy](https://www.federalreserve.gov/disclaimer.htm)):
"Unless otherwise indicated, information on Board's website is in the public domain and may be copied and distributed without
permission. Please cite to the Board as the source of the information."

**FHFA** (House Price Index; Monthly Interest Rate Survey, used only to set the mortgage-rate spread)
([policy](https://www.fhfa.gov/about/fhfa-policies/website-privacy-policy)): "Generally, information and materials produced by
Federal agencies, including FHFA, are in the public domain and may be copied and distributed without permission." and "All
services that use data developed by FHFA must prominently display the following notice with the application: 'This product uses
FHFA data but is neither endorsed nor certified by FHFA.'"

**BLS** (CPI) ([copyright information](https://www.bls.gov/opub/copyright-information.htm)): its material "is in the public
domain"; "You are free to use our public domain material without specific permission, although we do ask that you cite the Bureau
of Labor Statistics as the source." Some BLS series are fetched through FRED, whose [terms](https://fred.stlouisfed.org/legal/)
restrict storing and redistributing "FRED Content"; fetching them from BLS directly is the cleaner route.

**Census ACS** (summary files): public data; the Census API metadata licenses the ACS tables under CC0.

**Not redistributable**: Ken French Data Library ("We do not allow redistribution of the data in any form, including in software
that is distributed."); Yahoo Finance ("You must not redistribute information displayed on or provided by Yahoo Finance.").
Robert Shiller's data page states no licence.
