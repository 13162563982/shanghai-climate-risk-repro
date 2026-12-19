For Table 9 and U69 see synthesis/README.md. Run python -B verify.py for the numerical comparisons.

For U64 to U68 and S33 see channels/README.md. Run python -B verify.py to reproduce channels contrasts.

For U58 to U63 and S32 see validation/README.md. Run python -B verify.py to reproduce validation contrasts.

For U52 to U57 and S31 see damage/README.md. Run python -B verify.py to reproduce damage contrasts.

For U47 to U51 see portfolio/README.md. Run python -B verify.py to reproduce portfolio contrasts.

For U43 to U46 and S30 see selection/README.md. Run python -B verify.py to reproduce regional rates and extreme-member diagnostics.

For U40 to U42 and S29 see barriers/README.md. Run python -B verify.py to reproduce paired profile and service contrasts.

For U36 to U39 see hydro/README.md. Run python -B verify.py to reproduce station differences, paired tidal controls and district ranks.

For U34 and U35 see influence/README.md. Run python -B verify.py to reproduce district counts and paired parent omissions.

Open comparison/annual.csv and comparison/events.csv for Tables U10 and U23. See comparison/README.md for units, period scores and stage tests. Run python -B verify.py to regenerate and compare.

# Shanghai typhoon risk R05 reviewer reproduction

Extract this archive and run `python -B verify.py` with Python 3.11 or newer.
The entry point needs the standard library and has no network calls. It writes
recomputed CSV tables to `recomputed` and checks key numeric summaries against
independently aggregated author outputs. Read `manifest.json` for SHA-256
checksums, the catalogue names, and the mapping from configuration numbers to
catalogue, seed, member count, scenario, loss method and defence profile.

The compressed inputs contain event-level city results and district aggregates
across the native, hourly and 5-seed by 3-size perturbation catalogues. They contain
no building-level inventory, addresses, claims or listing records. The verifier
checks all supplied event weights, the 16-district sums and compound loss
accounting. It recomputes annual wind and surge components, district rankings and
A/B/C contrasts for 1945–2023, 1980–2023 and 1995–2023. Costs use 2019 CNY. The
surge contribution includes the joint adjustment. An event receives the parent's
window-specific annual frequency divided by its archived number of members.
The three profiles represent open boundaries, the idealised coastal crest,
and the added idealised Huangpu protection.

The open-profile factorial study uses annual district aggregates as its starting
point for all 162 catalogue-by-window, propagation, wind onset and damage curve
combinations on the matched four-use portfolio. The verifier recomputes relative
losses per thousand, ordinal ranks, city shares, 54 paired changes in percentage
points and strict upward crossings of half the total. The nine primary groups
are also checked against the event-level reconstruction.

See ACCESS.md and sources.csv for source locators and access restrictions.
The verifier also runs cri/verify_cri.py on 372 processed monthly inputs, reconstructs
the damage multiplier and monthly CRI, reruns the 24-order attribution, computes annual
model/bulletin contrasts and retrospective fold errors, and runs the independent
coupling, river-response, valuation and frequency/severity checks. See the module READMEs for their inputs.

The archive includes aggregate housing-model diagnostics used in the revision:
price-only correlation intervals for 6-, 12- and 24-month moving blocks, current
145-month serial-dependence statistics, fixed-origin holdout scores, parameter
bootstrap summaries, and fit-convergence and boundary counts. These are derived
summaries; restricted provider price records are not included and cannot be
reconstructed from this archive.

The package also provides the 1993–2023 monthly CRI and its H/E/V/D decomposition.
The verifier checks that the four Shapley contributions reconstruct each index value,
that the monthly dates are continuous, and that the December 2023 anchor matches the
reported value. The decomposition is a historical output series, not a substitute for
the upstream population, hazard and land-cover inputs used to estimate it.

The index inputs are paired simulated paths. The verifier recomputes monthly
quantiles for the pure housing alternative in the dynamic scenario and December
2050 quantiles for its fixed hazard drift counterpart. It recomputes matched
500-path index endpoints for the pure, fixed and dynamic tail-loss alternatives
and their changes relative to the December 2023 index anchors and the 2050
reference. The December 2023 anchors are frozen model inputs. CCHI for each
path is the square root of the product of CRI and HSI.

The tabular outputs support independent reconstruction of the plotted loss
and index estimates. Wind-field, inundation and building-level loss generation,
housing-price model estimation, forest plots or map production, and the complete
stochastic uncertainty experiments require the author environment and inputs.
Read the main paper and Supplementary Information for the data sources,
limitations and geographic scope. The included model output tables contain
derived summaries for reproducibility.

This submission copy adds the Huangpu sensitivity analyses in Supplementary Table U18. The outputs start from simulated aggregates. See river/README.md. The baseline v2.0.2 public tag predates this addendum.

Version v2.0.4 adds the Table U19 attribution and denominator tests. See allocation/README.md.

Version v2.0.5 adds timing/README.md for the age and tail diagnostics in Table U20.

Version v2.0.6 adds pairing/README.md for Table U21 and Figure S22.

Version v2.0.7 adds levels/README.md for Table U22 and Figure S23.

Version v2.0.8 adds transfer/README.md for Table U23 and Figure S24.

Version v2.0.9 adds trace/README.md for Table U24 (historical calibration).

Version v2.0.10 adds drivers/README.md for Table U25 (index attribution and sensitivity).

Version v2.0.11 adds housing/README.md for Table U26 (price stress, threshold fits and sensitivity).

Version v2.0.12 adds dependence/README.md for Table U27 (historical estimates, achieved ranks and rematching).

Version v2.0.13 adds composite/README.md for Table U28 (fixed-tail replay and monthly joint trajectories).

Version v2.0.14 adds interaction/README.md for Table U29 (submitted defence replay and stage stress).

Version v2.0.15 adds the matched astronomical tide switch in Supplementary Table U30. See tide/README.md.

Version v2.0.16 adds matched sea-level experiments in Supplementary Table U31. See offset/README.md.

Version v2.0.17 adds project node checks and Table U32 and U33 controls. See spec/README.md.
