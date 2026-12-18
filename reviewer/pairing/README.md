# Related statistics for climate and housing simulations

From the reviewer root run `python -B verify.py` (Python 3.11+ standard library).
For the optional vector pages with ReportLab installed, follow with
`python -B pairing/draw.py`. The output is recomputed/U21_S22.pdf.

- pair_monthly.csv and pair_ranks.csv use the primary seed 42 monthly paths
  in data/index_monthly_paths.csv.gz. Each month is reranked across 500
  pairs. pairing_U21.json summarises these results by scenario. The historical
  Spearman target is estimated across time, a different sampling dimension.
- simulated.csv supplies unpaired climate and housing time means (cbar, hbar)
  and December 2050 values (cend, hend) for the price-only model. Each seed
  and scenario has 1,000 draws. Path IDs start at 1. The 500 sample takes
  the first half before reordering. random500 and random1000 are one-based
  permutation indices for the random control (zero outside the smaller sample).
  Each uses NumPy default_rng with SeedSequence([seed,510,841]).
- pair_controls.csv recomputes 150 rows across seeds, sizes, scenarios and
  rules. Rank matching uses the historical target and 12-month block limits
  in data/housing_association_blocks.csv, plus zero. It applies the same
  rank residualisation and score search as the scientific implementation.
  Each comparison uses the reference median for that seed, size and rule.
  joint counts simultaneous strict exceedances of the two empirical marginal
  90th percentiles (linear interpolation) in the final month.
- The seeds are 42, 1501, 2843, 4181 and 7907. Rules reuse the same marginal
  simulations. Ranges summarise sensitivity. The overlapping sample sizes
  do not represent independent experiments. Pairing does not estimate the
  dependence of extremes, lags or causal responses.

The author-side script regenerates the simulated summaries with the full
R05 workspace, pinned scientific environment and upstream inputs. The public
check starts from released simulated values. It cannot regenerate provider
prices or the fitted marginal models from those summaries.