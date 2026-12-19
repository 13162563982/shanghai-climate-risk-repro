# Shanghai typhoon risk — R05

Reproduction materials for *How storm catalogues shape typhoon risk estimates for buildings and housing in Shanghai*. Version v2.0.27 accompanies the response to reviewers at the existing repository address. It has a clean history that contains neither the v1 data snapshot nor its release attachments. Figure 4b now uses the matched factorial contrasts with runoff and coupling disabled for the first five comparisons. The joint tide and setup experiment is reported separately. Figure 7b uses a linear threshold of 1 million 2019 CNY. These plotting corrections leave the simulated losses and index paths unchanged. See [source access](reviewer/ACCESS.md) for FABDEM terms. The reviewer directory contains aggregate housing-index block-length, serial-dependence, fixed-origin forecast, parameter-bootstrap and fit-convergence diagnostics. Provider price records remain excluded.

## Which assumptions change the conclusions?

[Recompute Table 9 and U69](reviewer/synthesis/README.md) from matched open-profile loss estimates and conditional index comparisons. The analysis reports the number of wind-majority transitions among all settings and among those initially below 50% wind. These are counts in overlapping designs. No new provider inputs are required. The current parameter register can be redrawn with reviewer/spec/draw.py.

## What changes when housing stress includes physical loss?

[Separate loss channels and housing assignments](reviewer/channels/README.md) using monthly model indices, resampling starts and simulated path summaries. Repeat the historical correlation checks, cross damage feedback with three housing definitions and compare fixed and changing assignments. Matching ranks of path means does not establish monthly dependence or a price response.

## External outcomes and rolling index evaluation

[Climate index diagnostics](reviewer/validation/README.md) compare reported losses, affected people and cropland with storm activity and the broader index. Recompute annual and monthly associations, 23 sensitivity cases and rolling errors from supplied factors and simulated draws. The cover extrapolation was explored after inspecting errors. Reconstructing the index does not validate monetary loss predictions.

## Damage functions and floor offsets

[Damage diagnostics](reviewer/damage/README.md) separate flood rates from exposed value. Recompute the 3,024 open comparisons, including decreases. Shape and offset scenarios are uncalibrated. The four new outputs start from aggregate components.

## Building portfolio and prices

[Exposure diagnostics](reviewer/portfolio/README.md) compare use labels, district stock, pricing tiers, floor assumptions and joint changes. Recompute from district sums and compare distinct stock definitions. © OpenStreetMap contributors, European Union JRC and Shanghai statistical yearbook, see attribution and access instructions there.

## Check regional occurrence and loss concentration

[Selection tests](reviewer/selection/README.md) compare nested parent radii, storm passage and coastline crossings, alternative weights, family and member influence, and five draws. See S30 redraw instructions there. All results are conditional on the specified samples.

## Separate background water from weather-related increments

[Defence evidence and paired tests](reviewer/barriers/README.md) cover four protection profiles, gate and wall evidence, removals of service on fixed routes and an optional redraw of S29. Storm-window differences do not quantify actual engineering benefits.

## Examine the water level used for loss calculations

[Gauge and tidal experiments](reviewer/hydro/README.md) compare five water-level rules, common radar coverage, annual losses and storm omissions. Matched background runs quantify how much of the prescribed water loss remains when meteorological anomalies are removed. The stages are scenarios with no measured terrain-to-gauge offset.

## Check the role of individual storms

[District wind cases and paired storm omissions](reviewer/influence/README.md) reproduce U34 and U35. The command below recomputes 3,528 paired omissions and checks district summaries for five reports from processed model outputs. The results describe sensitivity to assumptions. No individual repair costs are inferred.

## Compare bulletin and simulated losses

Open the [annual table](reviewer/comparison/annual.csv), [eight storms](reviewer/comparison/events.csv), [period scores](reviewer/comparison/scores.csv) and [54 stage comparisons](reviewer/comparison/stages.csv). See the [units and interpretation](reviewer/comparison/README.md) and [provider access register](reviewer/comparison/access.csv). The command below checks the four files against fresh calculations. The bulletin covers multiple sectors. These comparisons cannot establish the cost of structural repairs.

The earlier v1 deposit is withdrawn. Some historical objects may still resolve outside the current branch and tags. Do not reuse or redistribute archived provider files. Use the current version and obtain original products from their providers.

## Run the independent checks

Use Python 3.11 or newer. The numerical checks use only the standard library. No network connection, Git LFS, environmental data downloads or previous releases are needed. From the checked-out repository root run

```
python -B check.py
```

`check.py` verifies sizes and SHA-256 in `PUBLIC_FILES.csv` and runs the independent review checks. To check bytes alone use `python -B check.py --files-only`. Computed tables appear in the corresponding `recomputed/` directories underneath `reviewer/`. See the reviewer README and nested numeric README for file definitions, units, experimental controls and coverage.

1. The event-level verifier starts with simulated city and district losses, factorial district summaries, index anchors and paired paths. It checks catalogue weighting, the 16 districts, loss decomposition, inter-catalogue comparisons and conditional index summaries. Family weights in an analysis window use the number of calendar years in that window, including years without selected storms.
2. The historical CRI check starts with 372 monthly processed city-level hazard, exposure and surface-cover components and the monthly model loss. It rebuilds smoothed damage feedback and checks the supplied D series. It uses 6 to 12 available months for the trailing average, June 1993 as 100 and all 24 orders for Shapley decomposition. The 367 monthly decompositions appear in `cri_and_contributions.csv`.
3. The additional numeric check starts with district-event amounts and changes relative to the reference. It reproduces the separate coupling sweep, the Huangpu response correction, scenario comparisons and district rankings.

4. The exposure check starts with district-year amounts and valuation control totals. It recomputes the city and 16-district results for alternative replacement costs, area and age configurations.

5. The index sensitivity check recomputes both fixed and rematched joint medians from 500 paired simulation endpoints per design. These checks apply to the index, not to the annual physical loss estimate.

## Data access

- [Historical source register](provenance/legacy_sources.csv) covers provider access and excluded historical layers. A listed product may have been superseded. V1 inputs and previously released files are unnecessary for the reviewer checks.
- [Upgrade sources](provenance/upgrade_sources.csv) identifies versions, checksums, roles and access limits. [Supporting evidence](provenance/evidence_sources.csv) lists source records for case studies and diagnostic data.
- [Upstream retrieval table](provenance/upstream_downloads.csv) lists optional original sources, checksums and transfer sizes. Use `python -B download.py` to list the files without downloading. To retrieve a specific file run `python -B download.py --download --match 583620-99999-2018.gz`. Repeat with `--check` in place of `--download` for offline verification. Use a distinct substring or omit `--match` for the full list. Retrieved data stay under `upstream_cache/`. Provider updates may cause hash failures. Do not silently replace the vintage used in the study.

The [CMAB v7 Shanghai archive](https://doi.org/10.6084/m9.figshare.27992417.v7) contains all 105 components of the 21 shapefile sets used for the building inventory. File 53799290 was matched to the author inputs by SHA-256. Run `python -B download.py --download --match CMAB-v7` to retrieve the 337,102,437-byte source and verify every member. DataCite records CC BY 4.0 whereas the Figshare v7 record leaves its licence fields blank. This project uses direct retrieval without mirroring the archive. Community attributes, construction-year matching and other derived assignments are separate inputs.

## Scientific source and limits

The [source guide](SCIENCE.md) identifies the original model modules and Windows environment locks. The code is provided for inspection and reuse subject to data access. The public calculation begins at the processed inputs described above. It does not rebuild the original meteorological products, storm ensemble, inundation and individual building losses, price model, all sensitivities or manuscript artwork from raw data. In particular, source-specific processing of temperature grids, community attributes, exact housing-price vintages, matching files and administrative layers must be obtained separately under provider terms. Neither public GSOD observations nor other commercial price editions have been shown to reproduce those processed inputs exactly.

## Rights

The inherited MIT notice in [LICENSE](LICENSE) covers the original software. The authors retain rights in new materials unless separately licensed. No licence to provider records is granted by the repository. The study-area figure uses NOAA ETOPO 2022, Natural Earth, geoBoundaries and OpenStreetMap. FABDEM is used in the numerical model, not as the figure basemap, and the original raster is not included. The author-created atlas PDF and PNG are presentation outputs. Rebuilding the spatial figure requires private building inventory inputs, which are absent from the public repository. Cite original data producers using the source registers.

## Huangpu River sensitivity in Supplementary Table U18

Version v2.0.3 adds the four-parameter tests and the paired original and corrected response curves. Running the main command also produces `reviewer/recomputed/huangpu_U18.json`. See [the input definitions](reviewer/river/README.md) and [the experiment protocol](reviewer/river/protocol.md).

The verifier uses annual district losses and catalogue aggregates. It checks all 16 district sums, the matched catalogue comparisons, the effective reach bound and the defence contrasts under regional stages and a uniform 1 m increase. The counts describe a model grid with shared inputs. The threshold anchors and propagation distances have no independent historical calibration.

The author-side scripts in `science/model_upgrade/finalization/numeric/river4` require the full upstream scientific workspace, including terrain and building inputs that are excluded from this release. The v2.0.2 baseline estimates and figures are unchanged.

## Optional district age comparison

After downloading this revision, run `python -B district_age.py` from the repository root with Python 3.11 or newer. This additional check uses the unmodified v2.0.3 exposure files. It writes `recomputed/district_age.json`. The two community-year designs agree on matched residences and differ only on missing years. In each of 27 comparisons, the rank pairs list the oldest assignment first and the district-by-height mixture second. Keys ending in `_mix_vs_primary` compare CMAB first with the community mixture second. The three historical windows overlap. Counts across settings describe sensitivity, without probability weights.

The optional calculation starts from aggregated district-year losses. It cannot verify the underlying building ages or reconstruct individual matches.

## Allocation of overlapping wind and surge damage (Table U19)

Run `python -B check.py`. The new outputs in `reviewer/recomputed/` are
`attribution_U19.json` and `attribution_pairs.csv`. They compare three accounting
rules, recompute both avoided fractions and use paired paths for the two 2050
comparisons. The additional inputs are annual model aggregates. See
[the allocation guide](reviewer/allocation/README.md). The calculations require
no restricted data. Rebuilding those aggregates in the author environment
requires the U18 routes, U5 losses and the coupling audit. The scripts are
under `science/model_upgrade/finalization/numeric/r1m5/`. Run `run.py` and
`run.py --amplify` after those upstream stages.

## Age classification and historical timing (Supplementary Table U20)

Version v2.0.5 adds a second endpoint for the centred and trailing window comparison.
Run `python -B check.py` to compute `reviewer/recomputed/timing_U20.json` and
`reviewer/recomputed/window_support.csv`. See [the timing notes](reviewer/timing/README.md).
The event calculation uses simulated member records. The association check
uses monthly rank statistics. The age checks use grouped counts. The underlying
individual age records and provider prices remain subject to separate access.

The optional `science/model_upgrade/finalization/numeric/r1minor/curves.py`
draws Supplementary Figures S4, S5 and S12 from the model constants using
NumPy and ReportLab. Run it with Python 3.11 or newer. It saves curves.pdf
beside the script. The accompanying author.py depends on the complete local
author workspace and source data, including upstream price and age inputs.

## Trajectory means and monthly correlations (Table U21 and Figure S22)

Version v2.0.6 compares five pairing rules with five seeds and two nested
sample sizes. Run `python -B check.py` to rebuild the diagnostics, then
`python -B reviewer/pairing/draw.py` with ReportLab to redraw the two
supplementary pages. See [the pairing notes](reviewer/pairing/README.md).
The public calculation uses simulated trajectories and summaries.
The optional author script under science/model_upgrade/finalization/numeric/r2n1/
requires a populated author workspace with access to the underlying data.

## Water-level offsets and loss dominance (Table U22 and Figure S23)

Version v2.0.7 compares annual wind and surge losses at 101 uniform offsets
for three windows, three profiles and 17 catalogues. Run `python -B check.py`
to recompute city totals, district rankings, area ratios and crossing brackets.
With ReportLab installed, run `python -B reviewer/levels/draw.py` for the
vector pages. See [the source and reuse notes](reviewer/levels/README.md).
The public calculation uses district aggregates and values adapted from
Liang et al. (2026), https://doi.org/10.1371/journal.pone.0343974 (CC BY 4.0).
Author-side regeneration needs upstream assets, terrain and wind checkpoints.

## Retrospective loss comparison (Table U23 and Figure S24)

Version v2.0.8 adds a 1995–2014 fit and a 2015–2023 evaluation against
multisector reports. Neither scaling rule improves later agreement. The
main model remains unscaled. Run `python -B check.py` for the fits, annual
deviations, year omissions and 17 catalogues. Run
`python -B reviewer/transfer/draw.py` with ReportLab for the vector pages.
See [inputs, event sources and access limits](reviewer/transfer/README.md).
City-level summaries and seven attributed CFDID rows (CC BY 4.0) support the comparison. Building identities,
floor-level records and provider inputs are not released.

## Historical calibration and local wind checks (Table U24)

The earlier period fit and the production loss estimates used different
settings. Version v2.0.9 adds an annual reporting reconciliation,
a reconstruction using the rounded wind parameter, the earlier district
totals and a case check. Run `python -B check.py`, followed optionally by
`python -B reviewer/trace/draw.py` with ReportLab to redraw U24.
See [sources, assumptions and limits](reviewer/trace/README.md).
The private exposure and hazard files required for an individual-building
replay are excluded. The main catalogue estimates are unchanged.

## Climate index attribution (Table U25 and Figure S25)

Compare the earlier and revised indices, their annual trends, population
and surface terms, matched 2050 scenarios and alternative hazard weights.
Run `python -B check.py` and optionally `python -B reviewer/drivers/draw.py`
with ReportLab. See [definitions and limits](reviewer/drivers/README.md).
The [author protocol](science/model_upgrade/finalization/numeric/r2m3/protocol.md)
documents the exploratory design. Shares describe a formula, not damage causation.

## Housing stress sensitivity (Table U26 and Figure S26)

Compare peak dates, period exclusion, influence of extreme returns and
conditional 2050 summaries. Run `python -B check.py` and optionally
`python -B reviewer/housing/draw.py` with ReportLab.
See [inputs and limits](reviewer/housing/README.md) and
[design](science/model_upgrade/finalization/numeric/r2m4/protocol.md).
Provider prices are excluded. Model refitting requires upstream inputs.

## Historical and achieved rank correlations (Table U27)

Run `python -B check.py` and optionally `python -B reviewer/dependence/draw.py`
with ReportLab. Recompute correlations and assignments, compare the old target
grid with alternative estimates, and cross the price fit with the target window.
See [inputs and limits](reviewer/dependence/README.md) and
[design](science/model_upgrade/finalization/numeric/r2m5/protocol.md).
The original monthly simulations and provider prices are excluded.

## Fixed tail and the composite index (Table U28 and Figure S27)

Run `python -B check.py` and optionally `python -B reviewer/composite/draw.py`
with ReportLab. Replay the submitted fixed-tail endpoint comparison and rebuild
the current monthly joint quantiles with price-only, fixed and dynamic housing
definitions. See [inputs and limits](reviewer/composite/README.md) and
[design](science/model_upgrade/finalization/numeric/r2m6/protocol.md).
The original provider and building records are excluded.

## Wind–surge damage interaction (Table U29)

Run `python -B check.py` to reaggregate the original defence EAL contrast
and all revised reference and +1 m tests, including district ranks and the
concentration of the coupling increment by storm family. See the
[inputs and limits](reviewer/interaction/README.md) and the
[experiment design](science/model_upgrade/finalization/numeric/r2m7/protocol.md).
These aggregates contain no source building or price records.

## Astronomical tide under matched site forcing (Table U30)

Run python -B check.py to compare the matched offshore tide conditions under
the same site meteorology, terrain routes and three defence scenarios. See
[inputs and limits](reviewer/tide/README.md) and the
[experiment design](science/model_upgrade/finalization/numeric/r2m9/protocol.md).
These model aggregates contain no original building, terrain or price records.

## Matched sea-level experiments (Table U31 and Figure S28)

Run python -B check.py for paired offsets, the earlier setup correction,
regional sensitivities and the two-factor decomposition. Recreate the
vector pages with python -B reviewer/offset/draw.py using ReportLab.
See [inputs and limits](reviewer/offset/README.md) and the
[design](science/model_upgrade/finalization/numeric/r2m10/protocol.md).

## Flood curve provenance and parameter checks (Tables U32 and U33)

Run python -B check.py for the 28 project nodes, 20 extension points,
WP3 class speeds, index normalisation, ranks and defence comparisons.
Recreate the four pages with python -B reviewer/spec/draw.py using ReportLab.
See [sources and limits](reviewer/spec/README.md).