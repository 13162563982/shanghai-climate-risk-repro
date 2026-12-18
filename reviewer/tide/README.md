
# Coastal thresholds and the astronomical tide switch

Supplementary Table U30 uses three matched track treatments and three historical windows. Run `python -B verify_tide.py` inside this directory or `python -B ../verify.py` for the full package. Run `python -B draw.py` with ReportLab after verification to recreate the vector table.

- `district_event.csv.gz` contains modelled structural losses aggregated by district and event. The signed interaction term deducts overlapping damage. All money columns use 2019 CNY.
- `events.csv.gz` contains the event family, year, member, profile, peak model stage, and wet-building count in the four-use portfolio. The data contain no original buildings, prices, terrain, or individual-building loss values.
- `primary` uses the regional tide-free stage. `site_no_tide` and `site_plus_tide` share the same scalar pressure and wind set-up time series, monthly anomaly, terrain routes, wind field and portfolio. The second adds nine offshore HAMTIDE harmonics before taking a peak. Both site variants use the original timestamps.
- A is open, B adds the idealised 6 m coastal threshold, and C retains B and changes the river response. The coastal setting has no surveyed vertical tie to an actual wall. A–B isolates the coastal change. B–C is the incremental river change. Percentage reductions divide by A under the same forcing.
- Each member has weight 1/Y in native and hourly catalogues and 1/(11Y) in the augmented catalogue, with Y the full calendar window. The parent counts and damage decomposition are checked before aggregation.

The tide-on calculation reproduces the frozen event and district-event model outputs. The offshore tide perturbation cannot establish historical tide phase, gate operation or defence performance. The original source for the coastal evidence is [the Changjiang Estuary South Channel Phase I environmental assessment, table 4.1-7, PDF page 105](https://www.mee.gov.cn/ywdt/gsgg/gongshi/wqgs_1/201809/W020210309392981491095.pdf#page=105). Its coastal table does not specify the vertical datum. [Shanghai water authority notice 389, Annex 1](https://swj.sh.gov.cn/cmsres/f4/f4daef77b8004f079150b12fe87a2a05/8f594d415fc8d073997b928cc391034e.pdf) gives the Wusong-datum river design levels. These documents are cited without redistributing their original files.

