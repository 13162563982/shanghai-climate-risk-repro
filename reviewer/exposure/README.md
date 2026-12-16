# Exposure sensitivity checks

Run `python -B verify_exposure.py` with Python 3.11 or newer. The script can be called from any working directory, uses only the standard library and writes to `recomputed/`. It checks input hashes and recomputes 243 city and 3,888 district summaries from 102,384 district-year rows, including years without storms.

## Inputs and scope

The four-use portfolio covers 555,111 residential, office, retail/business and industrial buildings. `coverage.csv` gives district counts. Of 403,131 residences subject to the age split (1–30 storeys, usable height), 45,296 lacked a community construction year. All had the building-inventory age proxy. The larger figure of 155,127 unmatched structures refers to the full 585,033-building inventory, including buildings outside this age split. Proxies do not establish true completion dates.

`district_exposure.csv` contains modelled district values in 2019 CNY. `district_year.csv.gz` contains sums of simulated wind and attributed surge losses, including damage overlap, before frequency weighting. An annual expectation divides the window sum by the number of calendar years and by the number of tracks per parent (1 for native or hourly, 11 for n10_s54, seed 54). Values are in 2019 CNY per year. Relative loss equals annual loss per 1,000 units of exposure, with exposure defined by the same valuation design. Compare A (open), B (coastal crest) and C (coastal and river barriers) only under the same forcing and valuation.

## Matched comparisons

- primary uses the CMAB building age proxy and 2019 structural replacement costs. The other eight designs hold storm tracks, wind, connected inundation, overlap, the Shanghai flood curves and the remaining model parameters fixed.
- oldest_missing and district_height_mix share the same community assignments where available. Only the 45,296 missing community years are changed from the oldest category to a probability mixture using the observed distribution within each of 16 districts and each of two height groups (1–6 or 7–30 storeys). The change from primary to either community-based variant also changes the source for matched buildings.
- res_listing2019 applies the matched 2019 listing proxy to the residential floor area and to the value of affected residential storeys. This comparison includes location and land value. It is a valuation sensitivity and does not estimate repair expenditure.
- retail9800 sets only retail/business cost to 9,800 CNY/m². nonres9800 applies that rate to all non-residential uses. retail_low and retail_high use 8,483.50 and 10,949.79 CNY/m² at the endpoints of the Shanghai retail proxy, against 9,720.10 in primary.
- uncapped uses original footprint areas for every matched use. The primary cap affects 8,351 buildings in the four-use portfolio.

The archive provides derived district aggregates and reaggregation code. It does not reproduce construction-year assignment or match private addresses to price quotations. It contains no individual quotations, shapes or building records.
