# Wind–surge damage interaction (Table U29)

Run `python -B verify.py` from the reviewer archive. You can also run
`python -B interaction/verify_interaction.py` directly.

- `v18_profiles.csv` supplies citywide wind, surge and physical-depth-only surge
  EAL under each archived defence profile and each of 26 coefficient settings.
  Wind and surge are in the submitted monetary valuation. The author replay
  regenerates these aggregates from 1,177 archived tracks, 585,033 structures,
  the submitted impact functions and event frequencies.
- `stress_extra.csv.gz` gives sparse changes in modelled attributed surge
  amounts relative to κ = 0 in the revised +1 m stage experiment. Absent cells
  add zero. The coupled cases all hold wind, routing, the flooded floor count,
  the Shanghai damage curve and other settings fixed. Runoff is off.
- `../coupling/event_district.csv.gz`, `../coupling/kappa_extra.csv.gz`
  and `../coupling/kappa_designs.csv` supply the frozen reference and +1 m base
  amounts, the reference increments and the same sensitivity design.

The script recomputes both defence denominators, wind and surge EAL, the
16-district ranks at reference and +1 m, and concentration by storm family.
The +1 m offset has no assigned probability. It does not estimate the outcome
of an actual flood or validate a combined wind-and-water repair function. The
archives contain no provider prices or individual building data. Replaying
building-level losses requires the author environment and restricted inputs.


After verification, run `python -B interaction/draw.py` from the reviewer folder
with ReportLab to regenerate the two vector pages of Table U29.
