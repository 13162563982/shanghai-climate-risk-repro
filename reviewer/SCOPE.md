# Verification scope for the R06.1 candidate

The reviewer ZIP opens directly at verify.py. The public repository preserves its Python sources under reviewer/, without the processed inputs. Paths here are relative to the reviewer ZIP root. In Python 3.11 or later, run:

    python -B verify.py
    python -B cri/verify_cri.py

The separate repository root has check.py. It can check the source inventory offline. A reviewer with the separately supplied ZIP can pass it to check.py for the full processed-input checks; no network access is needed for those checks. No server-side data access is granted. The older v2.0.27 has different calculations and sharing risks. Do not use it to reproduce this revision.

| Level | What the code does | Boundary |
|---|---|---|
| L1 | Author workflow for raw inputs | Not supplied as a complete runnable workflow. Hazard fields, hydraulic simulations, building records and price estimation require upstream access. |
| L2 | From 372 monthly factors and losses, rebuild D and 367 historical CRI values and their four contributions | The four weighted weather columns in drivers/factors.csv sum to H. H0 is a legacy comparator. In cri/cri_monthly.csv H,E,V,D are multipliers. In data/cri_historical_components.csv.gz they are contributions in index points. |
| L2 | Reorder simulated paths, form joint indices and recompute quantiles, correlations and retrospective scores | Path inputs and forecast draws are supplied. No price model is fitted. See indices/ and validation/. |
| L3 | Aggregate event panels, district totals and family summaries into annual losses, rankings and conditional comparisons | Includes paired assumptions, omissions, H08 comparisons and protection contrasts. No rerouting of flood water is performed. |
| L3 | Reconstruct comparison/annual.csv, events.csv, scores.csv and stages.csv from reported facts, CPI adjustments and model summaries | Multisector observations cannot validate repair costs. Blanks do not mean zero. |
| L4 | Check hashes, archived estimates, stored diagnostics and identities | The district-only, city-only and trimmed price controls in U49 are checked from rounded city displays. Detailed inputs for these contrasts are withheld. |

See ACCESS.md for conditions. The data minimisation measures reduce disclosure risk without establishing permission. U62 uses corrected A/B losses and paired endpoints in four controls. Future C draws are held fixed. No original price history, membership grid, building geometry or third-party licence is conveyed by these checks.
