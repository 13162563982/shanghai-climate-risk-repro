"""Reconstruct the historical CRI and four Shapley series from processed monthly inputs.

Python 3.11+, standard library. Run python -B verify_cri.py from any directory.
The four columns H, E, V and D are dimensionless component series, not provider
records. H is composite hazard, E is population, V is imperviousness and D is
the smoothed damage multiplier. loss is the monthly model loss in 2019 CNY.
"""
from pathlib import Path
from statistics import fmean
from itertools import permutations
from math import prod, log1p, isclose, isfinite
import hashlib
import csv

HERE = Path(__file__).resolve().parent
COMPONENTS = "HEVD"
DIGEST = "542413027443e5b84b34c7d1cb75db81d4e474636b52c122092ee17e6c581394"


def check(actual, expected, where, tolerance=2e-8):
    if not (isfinite(actual) and isclose(actual, expected, rel_tol=5e-12, abs_tol=tolerance)):
        raise ValueError(f"{where}: reconstructed {actual}, expected {expected}")


def rebuild():
    p = HERE / "cri_monthly.csv"
    if hashlib.sha256(p.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("cri_monthly.csv failed SHA-256 verification")
    with p.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if [r["date"] for r in rows] != [f"{y:04}-{m:02}-01" for y in range(1993, 2024) for m in range(1, 13)]:
        raise ValueError("Missing or unordered months in cri_monthly.csv")
    losses = [float(r["loss"]) for r in rows]
    raw, last = [], 0.0
    avg = fmean(losses)
    for loss in losses:
        last = 0.85 * last + 0.15 * log1p(loss / avg)
        raw.append(last)
    factors = []
    for r, value in zip(rows, raw):
        damage = 1 + 0.5 * (value / max(raw))
        check(damage, float(r["D"]), r["date"] + " damage", 1e-11)
        factors.append(tuple(float(r[k]) for k in "HEV") + (damage,))
    origin = factors[:6]
    normalizer = fmean(map(prod, origin))
    orders = tuple(permutations(range(4)))
    table = []
    for i in range(5, len(rows)):
        window = factors[max(0, i-11):i+1]
        cri = 100 * fmean(map(prod, window)) / normalizer
        # Enumerate mixed subsets on the Cartesian product of the two periods.
        # The mean of the product splits into two means across independent indices.
        game = []
        for mask in range(16):
            old = fmean(prod(f[k] for k in range(4) if not mask & (1 << k)) for f in origin)
            new = fmean(prod(f[k] for k in range(4) if mask & (1 << k)) for f in window)
            game.append(100 * old * new / normalizer)
        credit = [0.0]*4
        for order in orders:
            mask = 0
            for k in order:
                next_mask = mask | (1 << k)
                credit[k] += (game[next_mask] - game[mask]) / len(orders)
                mask = next_mask
        check(100 + sum(credit), cri, rows[i]["date"] + " decomposition")
        table.append([rows[i]["date"], cri, *credit])
    check(table[0][1], 100, "June 1993")
    for name, found, expected in zip(("CRI", *COMPONENTS), table[-1][1:],
            (1377.74114792456, 178.051412646463, 318.791635226763, 735.385303601745, 45.5127964495926)):
        check(found, expected, "December 2023 " + name)
    return table


if __name__ == "__main__":
    output = HERE / "recomputed"
    data = rebuild()
    output.mkdir(exist_ok=True)
    with (output/"cri_and_contributions.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["date","CRI","hazard_points","population_points","imperviousness_points","damage_points"])
        writer.writerows(data)
    print("Historical CRI verified from 372 monthly component records.")
    print("Validated", len(data), "monthly decompositions. December 2023:", data[-1])
