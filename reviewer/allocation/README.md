# Supplementary Table U19
Run python -B verify.py from the reviewer root. The program writes attribution_U19.json
and attribution_pairs.csv in recomputed/. Run python -B allocation/verify_allocation.py
for only the new summaries, after checking the manifest with the main command.
Inputs in this folder are author-generated city aggregates in 2019 CNY per year.
water and water_factorial contain standalone water damage on the same U18 routes
and water levels, with wind removed from the damage calculation only.
amplification splits the additional lookup damage and the nonnegative overlap.
baseline in this file denotes the historical class-specific coupling vector.
The last design adds the surface adjustment to that vector. all_zero is primary.
Use the paired output keys (start year, routing, onset, curve) for U5,
(start year, saturation, cap, decay) for river, the latter plus wind onset and
curve for connected, and (start year, design) for optional. Lengths are metres.
Each family of tests is separate. alpha is the fraction of the overlap deducted
from wind. The reference convention is 0. No individual building data are included.
The code checks loss conservation, reranks the dominant peril for all catalogues,
recomputes defence shares from event sums, and calculates CCHI using paired path
endpoints. Upstream asset matching, flood routes and damage fields require
the author workspace. See the protocol for denominators and comparisons.
