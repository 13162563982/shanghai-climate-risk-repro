# Projection stress tests

Run `python -B verify_rate.py` with Python 3.11 or later. The standard-library script recomputes the December 2050 medians from 500 paired endpoints per setting and writes `recomputed/rate_sensitivity.csv`. Its inputs are simulated indices. No provider price data or building records are supplied.

All variants use the same upgraded physical event amounts, annual population and land-cover series, and historical climate-index construction. These alternatives act only on the index projection. They do not change the physical annual-loss tables. Each row uses seed 42. The reference price-only housing distribution is common across scenarios. The primary cases correspond to the frozen main projections.

- arrival_only multiplies monthly Poisson rates by 1.05 or 1.08, compared with the unit multiplier. Inverse-CDF draws share the same uniforms. Existing event identities stay fixed and additional arrivals draw independent identities from the same calendar month.
- severity_only multiplies the sampled loss amounts by exp(0.068) or exp(0.095) before calculating the damage signal. The main shift is zero.
- old_drift_only changes the hazard drift from 1.25 to 1.50 for SSP2-4.5. The SSP5-8.5 reference value is already 2.0, so this is an identity check under that scenario.
- unit_drift_only sets the multiplier to 1.0 while retaining the scenario-specific urban inputs and event severities.
- HSI retains the primary assignment of housing trajectories to climate paths within each scenario. HSI_rematched repeats the trajectory-mean rank assignment after the one-factor change. In the latter comparison, sampling and reordering can move individual combined endpoints in either direction. The main paper uses the re-ranked comparison for the unit-drift control.

Each joint endpoint is the square root of the product of the corresponding climate and housing indices. The two medians use pairwise values before aggregation. Their differences measure model sensitivity under a finite ensemble and are not estimates of causal market responses.
