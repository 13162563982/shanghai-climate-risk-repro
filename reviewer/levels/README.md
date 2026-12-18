# Uniform stage offsets, Table U22 and Figure S23

Run python -B verify.py in the reviewer directory (Python 3.11+, standard library).
Run python -B levels/draw.py after verification to redraw U22_S23.pdf using ReportLab.

- liang.csv adapts Tables 3 and 5 of Liang, B. et al. (2026), Assessment of the compound impact of sea level rise, land subsidence and storm surge under climate change in ShangHai. PLOS ONE 21, e0343974. https://doi.org/10.1371/journal.pone.0343974
  Copyright 2026 Liang et al., https://creativecommons.org/licenses/by/4.0/.
  Selected years and columns transposed and joined. Cases 1, 2 and 3 are km².
  The stage_area.csv ratio is case 3 / case 2 for the same horizon.
- loss.csv.gz holds modelled district exposure (2019 CNY), wind EAL and attributed
  surge EAL (2019 CNY per year, columns 0 to 100 cm). Each row covers one
  district, catalogue, profile and historical start through 2023. n10_s54
  denotes ten perturbations per parent and seed 54. The nominal scan used
  native, hourly and n10_s54. The extension uses all existing 15 ensembles.
  A is open, B adds a 6 m coastal crest, C also adds the idealised river barrier.
  Each uniform stage offset replaces any scenario increment. The experiment
  holds wind fixed and excludes astronomical tides. Its 32 and 60 cm offsets
  borrow magnitudes only. They cannot reconstruct the inundation estimates.
- stage_city.csv sums across all 16 districts. stage_brackets.csv brackets
  the first grid point with attributed surge at least as large as wind.
  above_at_zero denotes a surge majority before any shift. not_reached means
  none through 100 cm. stage_district.csv reports absolute and relative
  ranks at six offsets (rank 1 largest, ties share minimum rank).
  These aggregates allow independent checks of losses, ranks and crossings,
  without redistributing building attributes, terrain or raw damage records.
- For authors with a populated R05 upstream workspace and the locked environment,
  run run.py, run.py --repeat, run.py --extended, then inputs.py in
  science/model_upgrade/finalization/numeric/r2n2. These author scripts
  require the corresponding original local sources and frozen checkpoints.
  They are not part of the standard-library check.