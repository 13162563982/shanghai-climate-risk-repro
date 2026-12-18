# Retrospective loss comparisons

Table U23 and Figure S24 use the same native, hourly and 15 perturbed
catalogues as the principal computations. Run `python -B check.py` at the
repository root or `python -B verify.py` in the reviewer folder.
After verification, `python -B transfer/draw.py` from the reviewer folder
requires ReportLab and writes a four-page vector reproduction in recomputed.
The calculations use the standard library. Only the optional drawing needs
ReportLab.

* transfer_scores.csv recomputes chronological comparisons. For 1995–2014
  there are nine Shanghai amounts. For 2015–2023 there are nine more.
  The two non-negative gains use only the earlier available years. The
  denominator of R-squared uses each scored period's own report mean.
  No multiplier is fitted on the all-zero C series. Scores applying A
  factors to B and C are distinguished from B factors fitted on B itself.
* transfer_influence.csv contains each single-year omission and coding
  scenarios, including adverse zero imputation. transfer_annual.csv records
  annual amounts and deviations. Missing reports in the main series stay blank.
* transfer_windows.csv uses full calendar denominators and equal within-family
  weights. For rule mean or ls in this file, the multiplier is applied to the
  flooded-floor rate capped at 1, before wind overlap. The main rule is raw.
  All monetary output columns in these three comparisons use million 2019 CNY.
* transfer_events.csv checks 54 event/profile/stage cases and recomputes
  2018 shares and event amounts. Source events follow the Ministry of Natural
  Resources China Marine Disaster Bulletins, archived links in data/bulletin.csv.
  PDF pages and table numbers are 2018 p.16 T3, 2019 p.11 T3, 2021 p.12 T3,
  2022 p.14 T4 and p.25 T8. The 2021 storm accounts for 5142.69 of 5147.39
  (10,000 nominal CNY). No separate Shanghai amount is listed for Ampil or
  Rumbia. A blank is not an observed zero.

The cfdid.csv extract adapts seven Shanghai rows from Cui, S. et al.,
CFDID: China Flood Disaster Impact Database (1994–2023), version 1.1 (2026),
https://doi.org/10.5281/zenodo.22918521, licensed under CC BY 4.0,
https://creativecommons.org/licenses/by/4.0/. We retained record IDs,
shortened the typhoon names and relabelled the nominal direct-loss column
in million CNY. These encompass typhoon impacts across sectors and cannot
be summed with or substituted for the marine bulletin series. The six cases
in U23 plus Jongdari (2018) are supplied for identification.

Inputs events.csv and bounded.csv are author-produced city-level model
summaries. The former has stage in m, offset in cm, wet and first-band counts,
and attributed surge, pathway and district-leader amounts in CNY. In the latter,
raw, mean and ls give attributed surge in CNY by member after rescaling by
1, 25.4294838364 and 23.5072173215 respectively with a floor-level cap.
Zero-surge rows are omitted. Here the term floor refers to the cost of the
physically flooded storey. The event calculation verifies net amounts and
mass accounting at the reference stage against the main event catalogue.
The figures also contain discussion and source annotations based on the
author audit. Exact centre identity, per-building depths, damage-band
assignment and the cap require upstream inputs. No building-level data,
provider tiles, price records, station series or original bulletins are included
in this folder. The repository terms apply to the new code and model summaries.

For authorised local regeneration with the R05 upstream directory populated,
run run_check.py and run_check.py --repeat in the matching numeric/r2m1
folder using the author environment, then inputs.py. The per-building outputs
remain private. Run transfer/verify_transfer.py with the path of a reviewer
folder before audit.py. Neither fit estimates Shanghai repair costs. The
source series spans sectors, the protection settings are hypothetical
and the earlier model development already used years in both periods.