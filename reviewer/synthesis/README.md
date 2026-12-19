# Assumptions, direction and magnitude

Run `python -B verify.py` from the reviewer directory. The final synthesis uses the already recomputed paired damage comparisons, accounting controls, path omissions, district and index summaries and historical block intervals. Outputs are `robustness_strata.csv`, `assumption_effects.csv` and `table9.csv`. The last file is the content of the main assumptions table. From the same directory, run `python -B synthesis/draw.py` with ReportLab to draw U69 as a two-page vector PDF.

The six rows are three overlapping year windows crossed with two routing algorithms. Each row contains 504 matched structural settings. The two upward crossing percentages divide by all comparisons or only those with a native wind share below one half. Neither quantity is an estimated probability. Removing the largest paths is a separate stress test with no weight redistribution. The comparison of gross and incremental water losses holds each tidal forcing fixed. The paired tail contrasts reuse each scenario's price assignments. The drift experiment reports both retained and rematched assignments. The historical block interval describes the historical coefficient only.

Nothing in the synthesis calibrates a new damage function, identifies an actual flood depth or provides access to the raw building or price inputs.

