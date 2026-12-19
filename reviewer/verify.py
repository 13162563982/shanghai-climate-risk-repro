"""Build and check the aggregate-only Shanghai R05 reviewer archive.

The builder requires the author's scientific Python environment. The included
verify.py entry uses the standard library and the numeric inputs in the archive.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import gzip
import hashlib
import io
import json
from math import isclose, isfinite, sqrt
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import zipfile


ROOT = Path(__file__).resolve().parents[1]
YEARS = (1945, 1980, 1995)
END = 2023
SEEDS = (54, 1501, 2843, 4181, 7907)
CATALOGUES = ("native", "hourly", *(f"n{n}_s{s}" for n in (10, 30, 50) for s in SEEDS))
KEY = ("catalogue", "seed", "perturbed_members", "scenario_id", "method", "profile")
EVENT = ("event_key", "parent_event_key", "parent_year", "member_id", "frequency")
VALUES = ("wind", "base_surge", "interaction", "total", "exposure")
EXTRA = ("year", "month", "residential_loss", "residential_exposure", "wet_buildings", "max_depth_m", "TWL_m")
PATH_TAG = ("seed", "n_paths", "branch", "scenario", "variant")
PROFILES = ("nodef", "coastal_crest_only", "full_defence")
PROFILE_ID = dict(zip(PROFILES, ("A", "B", "C")))
SERIES = ("CRI", "HSI", "CCHI")
TOLERANCE = {"rel_tol": 1e-10, "abs_tol": 5e-4}
DISTRICT_NAMES = dict(zip(
    "宝山区 长宁区 崇明区 奉贤区 虹口区 黄浦区 嘉定区 静安区 金山区 闵行区 浦东新区 普陀区 青浦区 松江区 徐汇区 杨浦区".split(),
    "Baoshan Changning Chongming Fengxian Hongkou Huangpu Jiading Jing'an Jinshan Minhang Pudong Putuo Qingpu Songjiang Xuhui Yangpu".split(),
    strict=True))


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_rows(path: Path):
    open_text = gzip.open if path.suffix == ".gz" else open
    with open_text(path, "rt", encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def write_rows(path: Path, rows) -> None:
    rows = list(rows)
    if not rows:
        return
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, tuple(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def verify_files(root: Path, manifest: dict) -> None:
    for entry in manifest["files"]:
        path = root / entry["path"]
        if not path.is_file():
            raise FileNotFoundError(f"Missing input {entry['path']}")
        if path.stat().st_size != entry["bytes"] or file_digest(path) != entry["sha256"]:
            raise ValueError(f"Invalid input {entry['path']}: expected SHA-256 {entry['sha256']}")


def mechanical_check(values: tuple[float, ...], label: str) -> None:
    wind, base, change, total, exposure = values
    if not all(map(isfinite, values)) or min(wind, base, total, exposure) < 0:
        raise ValueError(f"Invalid loss or exposure at {label}")
    if not isclose(wind + base + change, total, **TOLERANCE):
        raise ValueError(f"Loss components do not add up at {label}")


def weighted_add(target: list[float], values: tuple[float, ...], weight: float) -> None:
    for index in range(4):
        target[index] += values[index] * weight
    if target[4] and not isclose(values[4], target[4], **TOLERANCE):
        raise ValueError("Exposure changes within the fixed portfolio")
    target[4] = values[4]


def weight_for_window(start: int, members: int) -> float:
    return 1.0 / ((END - start + 1) * members)


def result_fields(values) -> dict:
    return dict(zip(VALUES, values)) | {"surge": values[1] + values[2],
                                       "wind_share": values[0] / values[3] if values[3] else None}


def family_count(families: dict, members: int) -> None:
    for parent, member_ids in families.items():
        if len(member_ids) != members or min(member_ids) != 0 or max(member_ids) != members - 1:
            raise ValueError(f"Missing or duplicate storm members for {parent}")


def verify_losses(root: Path, manifest: dict):
    cities, districts, defences, seed_ranges = [], [], [], []
    seed_groups = defaultdict(list)
    crosswalk = {}
    reference_parents = None
    district_total_columns = [f"{code}_{quantity}" for code in manifest["districts"] for quantity in VALUES]
    tally = {"events": 0, "district_event_rows": 0}
    for catalogue in manifest["catalogues"]:
        members = catalogue["members_per_family"]
        configs = catalogue["configurations"]
        count = len(configs)
        events_path = root / catalogue["event_path"]
        districts_path = root / catalogue["district_path"]
        annual = defaultdict(lambda: [0.] * 5)
        by_district = defaultdict(lambda: [0.] * 5)
        count_families = defaultdict(lambda: defaultdict(set))
        parents = {}
        end_of_districts = object()
        district_rows = read_rows(districts_path)
        for row in read_rows(events_path):
            district_row = next(district_rows, end_of_districts)
            key = row["event_key"]
            config = int(row["configuration"])
            if not 0 <= config < count:
                raise ValueError(f"Unknown configuration {config} for {key}")
            if district_row is end_of_districts or district_row["event_key"] != key or \
                    district_row["configuration"] != row["configuration"]:
                raise ValueError(f"City and district records do not align at {catalogue['name']} {config} {key}")
            parent, year = row["parent_event_key"], int(row["parent_year"])
            member = int(row["member_id"])
            if year != int(parent[:4]) or key != (f"{parent}_gen{member}" if member else parent):
                raise ValueError(f"Conflicting parent/member/event keys at {key}")
            if parent in parents and parents[parent] != year:
                raise ValueError(f"Parent year inconsistent across configurations at {parent}")
            parents[parent] = year
            if not isclose(float(row["frequency"]), 1.0 / (81 * members), rel_tol=1e-12):
                raise ValueError(f"Base archive event frequency is invalid at {key}")
            if member in count_families[config][parent]:
                raise ValueError(f"Duplicate member at {key} in configuration {config}")
            count_families[config][parent].add(member)
            tally["events"] += 1
            values = tuple(float(row[column]) for column in VALUES)
            mechanical_check(values, f"city/{key}")
            all_district = [float(district_row[column]) for column in district_total_columns]
            district_vectors = [tuple(all_district[i: i + 5]) for i in range(0, len(all_district), 5)]
            for district, vector in zip(manifest["districts"], district_vectors):
                mechanical_check(vector, f"{district}/{key}")
            for total_city, parts in zip(values, zip(*district_vectors)):
                if not isclose(total_city, sum(parts), **TOLERANCE):
                    raise ValueError(f"Districts fail to sum to city result at {key}")
            tally["district_event_rows"] += len(district_vectors)
            for start in YEARS:
                if start <= year <= END:
                    weight = weight_for_window(start, members)
                    weighted_add(annual[config, start], values, weight)
                    for district, vector in zip(manifest["districts"], district_vectors):
                        weighted_add(by_district[config, start, district], vector, weight)
        if next(district_rows, end_of_districts) is not end_of_districts or len(count_families) != count:
            raise ValueError(f"Unexpected district/configuration count for {catalogue['name']}")
        if reference_parents is None:
            reference_parents = parents.copy()
        elif reference_parents != parents:
            raise ValueError(f"Storm families or parent years changed in {catalogue['name']}")
        for config, families in count_families.items():
            family_count(families, members)
            if parents.keys() != families.keys():
                raise ValueError("Models were evaluated on different storm families")
            for start in YEARS:
                output_key = dict(zip(KEY, configs[config])) | {"start_year": start, "end_year": END}
                exposure = annual[config, start][4]
                city = output_key | result_fields(annual[config, start]) | {
                    "families": sum(start <= year <= END for year in parents.values()),
                    "annual_parent_weight": 1.0 / (END - start + 1),
                    "annual_member_weight": weight_for_window(start, members),
                    "total_per_thousand": 1000.0 * annual[config, start][3] / exposure,
                }
                cities.append(city)
                if city["catalogue"] == "expanded" and city["method"] == "primary" and city["profile"] == PROFILES[0]:
                    seed_groups[city["scenario_id"], start, city["perturbed_members"]].append(city)
                parts = [output_key | {"district": district} | result_fields(by_district[config, start, district])
                         for district in manifest["districts"]]
                for part in parts:
                    part["total_per_thousand"] = 1000.0 * part["total"] / part["exposure"]
                for column, rank in (("total", "absolute_rank"), ("total_per_thousand", "relative_rank")):
                    ordered = sorted(parts, key=lambda item: (-item[column], item["district"]))
                    for position, part in enumerate(ordered):
                        if position and part[column] == ordered[position-1][column]:
                            part[rank] = ordered[position-1][rank]
                        else:
                            part[rank] = position+1
                districts.extend(parts)
                crosswalk.setdefault(tuple(str(city[column]) for column in KEY if column != "profile") + (start,),
                                     {})[city["profile"]] = city
    for key, profiles in sorted(crosswalk.items()):
        if tuple(sorted(profiles)) != tuple(sorted(PROFILES)):
            raise ValueError(f"Incomplete A/B/C defence contrast {key}")
        a, b, c = (profiles[profile] for profile in PROFILES)
        for defended, previous in [(b, a), (c, b)]:
            row = {column: defended[column] for column in KEY}
            row.update(start_year=a["start_year"], end_year=END, total=defended["total"],
                       wind=defended["wind"], surge=defended["surge"],
                       remaining_eal_cny_per_year=defended["total"],
                       marginal_avoided_eal=previous["total"] - defended["total"],
                       avoided_eal_cny_per_year=a["total"]-defended["total"],
                       avoided_total_fraction=1-defended["total"]/a["total"] if a["total"] else None,
                       avoided_surge_fraction=1-defended["surge"]/a["surge"] if a["surge"] else None)
            defences.append(row)
    for (scenario, start, members), items in sorted(seed_groups.items()):
        shares = [item["wind_share"] for item in items]
        seed_ranges.append({"catalogue": "expanded", "scenario": scenario, "start_year": start,
                            "members": members, "seeds": len(items), "point_min": min(shares),
                            "point_max": max(shares), "above_half": sum(share > .5 for share in shares),
                            "wind_share_mean": statistics.mean(shares),
                            "eal_mean_cny_per_year": statistics.mean(item["total"] for item in items)})
    return cities, districts, defences, seed_ranges, tally


def quantile(values: list[float], q: float) -> float:
    values = sorted(values)
    pos = q * (len(values) - 1)
    index = int(pos)
    return values[index] + (pos - index) * (values[min(index + 1, len(values) - 1)] - values[index])


def ranks(values: list[float]) -> list[float]:
    sorted_indices = sorted(range(len(values)), key=values.__getitem__)
    result = [0.] * len(values)
    start = 0
    while start < len(values):
        end = start + 1
        while end < len(values) and values[sorted_indices[start]] == values[sorted_indices[end]]:
            end += 1
        for idx in sorted_indices[start:end]:
            result[idx] = (start + end + 1) / 2
        start = end
    return result


def add_path_quantiles(row: dict, data: list[tuple[float, float]]) -> dict:
    for label, values in zip(SERIES, zip(*[(c, h, sqrt(c * h)) for c, h in data])):
        for p in (.1, .5, .9):
            row[f"{label}_p{int(p*100)}"] = quantile(values, p)
    return row


def verify_indices(root: Path):
    paths = defaultdict(dict)
    for row in read_rows(root / "data/index_monthly_paths.csv.gz"):
        key = tuple(row[label] for label in PATH_TAG)
        month, case = int(row["month"]), int(row["path"])
        if not all(isfinite(float(row[item])) and float(row[item]) >= 0 for item in ("CRI", "HSI")):
            raise ValueError(f"Invalid index path {case}")
        if case in paths[key, month]:
            raise ValueError(f"Duplicate path {key}/{month}/{case}")
        paths[key, month][case] = (float(row["CRI"]), float(row["HSI"]))
    monthly = []
    for (key, month), values in sorted(paths.items()):
        if set(values) != set(range(1, int(key[1]) + 1)):
            raise ValueError(f"Loss of paired paths {key}/{month}")
        monthly.append(add_path_quantiles(dict(zip(PATH_TAG, key)) | {"month": month}, list(values.values())))

    paired = defaultdict(dict)
    for item in read_rows(root / "data/index_paired_endpoints.csv.gz"):
        key = tuple(item[label] for label in PATH_TAG)
        case = int(item["path"])
        if case in paired[key]:
            raise ValueError(f"Duplicate paired endpoint at {key}/{case}")
        paired[key][case] = tuple(float(item[column]) for column in ("CRI_last", "HSI_last", "CRI_mean", "HSI_mean"))
    endpoints = {tuple(row[column] for column in PATH_TAG): dict(row) for row in monthly if row["month"] == 324}
    for key, data in sorted(paired.items()):
        if set(data) != set(range(1, int(key[1]) + 1)):
            raise ValueError(f"Loss of paired endpoints {key}")
        candidate = add_path_quantiles(dict(zip(PATH_TAG, key)) | {"month": 324},
                                      [arr[:2] for arr in data.values()])
        if key in endpoints:
            for column in (field for field in candidate if "_p" in field and field not in PATH_TAG):
                if not isclose(candidate[column], endpoints[key][column], **TOLERANCE):
                    raise ValueError(f"Monthly paths and separate reported endpoints differ at {key} {column}")
        c, h, c_mean, h_mean = zip(*data.values())
        candidate["spearman_endpoint"] = statistics.correlation(ranks(list(c)), ranks(list(h)))
        candidate["spearman_path_mean"] = statistics.correlation(ranks(list(c_mean)), ranks(list(h_mean)))
        endpoints[key] = candidate
    origin = {tuple(row[column] for column in PATH_TAG): row for row in read_rows(root / "data/index_origin_2023.csv")}
    for key, row in sorted(endpoints.items()):
        baseline_key = (*key[:3], "baseline", key[4])
        anchors = [float(origin[key][f"{label}_2023"]) for label in SERIES]
        if not isclose(sqrt(anchors[0]*anchors[1]), anchors[2], **TOLERANCE):
            raise ValueError(f"The December 2023 index anchors violate the joint-index formula at {key}")
        for item in SERIES:
            row[f"{item}_from_2023_pct"] = 100.0 * (row[f"{item}_p50"]/float(origin[key][f"{item}_2023"])-1.0)
            row[f"{item}_from_sameyear_pct"] = 100.0 * (row[f"{item}_p50"]/endpoints[baseline_key][f"{item}_p50"]-1.0)
    return monthly, list(endpoints.values())


def verify_historical_cri(root: Path, expected: dict) -> dict:
    rows = list(read_rows(root / "data/cri_historical_components.csv.gz"))
    if len(rows) != int(expected["rows"]):
        raise ValueError(f"Historical CRI component series has {len(rows)} rows, expected {expected['rows']}")
    previous = None
    for row in rows:
        date = row["date"]
        if previous is not None:
            year, month = map(int, previous[:7].split("-"))
            want = f"{year + (month == 12):04d}-{1 if month == 12 else month + 1:02d}"
            if date[:7] != want:
                raise ValueError(f"Historical CRI series is not monthly at {date}")
        values = {key: float(row[key]) for key in ("CRI", "H", "E", "V", "D")}
        if not all(isfinite(value) for value in values.values()):
            raise ValueError(f"Non-finite historical CRI component at {date}")
        calculated = 100.0 + sum(values[key] for key in ("H", "E", "V", "D"))
        if not isclose(calculated, values["CRI"], rel_tol=1e-10, abs_tol=5e-4):
            raise ValueError(f"Historical CRI components do not sum to the index at {date}")
        previous = date
    if rows[0]["date"][:7] != expected["start"] or rows[-1]["date"][:7] != expected["end"]:
        raise ValueError("Historical CRI component date range does not match the expected period")
    for key, value in expected["final"].items():
        if not isclose(float(rows[-1][key]), float(value), rel_tol=1e-10, abs_tol=5e-4):
            raise ValueError(f"Historical CRI December 2023 {key} differs from the frozen value")
    return {"rows": len(rows), "start": rows[0]["date"], "end": rows[-1]["date"],
            "CRI_December_2023": float(rows[-1]["CRI"]),
            "contributions_December_2023": {key: float(rows[-1][key]) for key in ("H", "E", "V", "D")}}


def serializable_row_key(row, cols):
    return tuple(str(row[col]) for col in cols)


def compare_expected(expected: list[dict], actual: list[dict], keys, columns, name: str) -> None:
    actual = {serializable_row_key(row, keys): row for row in actual}
    if len(actual) != len(expected):
        raise ValueError(f"Recomputed {name} covers a different number of rows")
    for row in expected:
        key = serializable_row_key(row, keys)
        if key not in actual:
            raise ValueError(f"Recomputed {name} is missing {key}")
        for column in columns:
            reference, value = row[column], actual[key][column]
            if reference is None and value is None:
                continue
            if isinstance(reference, str):
                if reference != value:
                    raise ValueError(f"Mismatch for {name} {column} {key}: {value} vs {reference}")
            elif value is None or not isclose(float(reference), float(value), **TOLERANCE):
                raise ValueError(f"Mismatch for {name} {column} {key}: {value} vs {reference}")


def normalize_for_publication(rows: list[dict]) -> list[dict]:
    return [{key: PROFILE_ID[value] if key == "profile" else value for key, value in row.items()}
            for row in rows]


FACTOR_KEY = ("catalogue", "start_year", "propagation", "onset", "curve")
FACTOR_METRICS = ("wind", "base_surge", "overlap", "surge", "total")


def verify_factorial(root: Path, expected: dict, districts: list[dict]):
    from itertools import product
    tags = ("native", "hourly", "expanded")
    expected_domain = set(product(tags, YEARS, ("connected", "legacy"),
                                  (23., 25.7, 28.5), ("Tu", "legacy_scaled", "legacy_unscaled")))
    primary = {(row["catalogue"], row["start_year"], row["district"]): row for row in districts
               if row["method"] == "primary" and row["profile"] == "nodef" and
               row["scenario_id"] in ("hist_replay", "present_2023_baseline") and
               (row["catalogue"] != "expanded" or (row["seed"] == 54 and row["perturbed_members"] == 10))}
    if len(primary) != 9 * 16:
        raise ValueError("Incomplete reference portfolio for factorial comparison")
    domain = defaultdict(dict)
    for row in read_rows(root / "data/factorial_district.csv"):
        key = (row["catalogue"], int(row["start_year"]), row["propagation"], float(row["onset"]), row["curve"])
        district = row["district"]
        if key not in expected_domain or district in domain[key] or district not in DISTRICT_NAMES.values():
            raise ValueError(f"Duplicate or out-of-domain factorial row {key} {district}")
        reference = primary[key[0], key[1], district]
        wind, base, overlap = (float(row[column]) for column in FACTOR_METRICS[:3])
        exposure = float(row["exposure"])
        if exposure <= 0 or not isclose(exposure, reference["exposure"], **TOLERANCE):
            raise ValueError(f"Factorial exposure mismatch {key} {district}")
        if overlap > 1e-5 or min(wind, base, base+overlap) < -1e-5:
            raise ValueError(f"Factorial wind, surge or overlap outside model domain {key} {district}")
        total = wind + base + overlap
        derived = dict(zip(FACTOR_KEY, key)) | {"district": district, "exposure": exposure, "wind": wind,
                  "base_surge": base, "overlap": overlap, "surge": base+overlap, "total": total,
                  "relative": 1000.*total/exposure}
        if key[2:] == ("connected", 25.7, "Tu"):
            for column in ("wind", "base_surge", "surge", "total"):
                if not isclose(derived[column], reference[column], **TOLERANCE):
                    raise ValueError(f"Factorial primary differs from event-level reconstruction {key} {district} {column}")
        domain[key][district] = derived
    if set(domain) != expected_domain or any(len(group) != 16 for group in domain.values()):
        raise ValueError("Factorial comparison requires the 162 matched configurations and all 16 districts")
    summary, all_districts = [], []
    shares = defaultdict(dict)
    for key, group in sorted(domain.items()):
        for item in group.values():
            for metric in ("total", "relative"):
                item[f"{metric}_rank"] = 1+sum(other[metric] > item[metric] for other in group.values())
            all_districts.append(item)
        city = dict(zip(FACTOR_KEY, key)) | {label: sum(rec[label] for rec in group.values())
                                             for label in FACTOR_METRICS}
        city["wind_share"] = city["wind"]/city["total"]
        shares[key[1:]][key[0]] = city["wind_share"]
        summary.append(city)
    pairs = []
    for key, proportions in sorted(shares.items()):
        pairs.append(dict(zip(FACTOR_KEY[1:], key)) | proportions |
                     {"change_pp": 100*(proportions["expanded"] - proportions["native"]),
                      "crosses_half": proportions["native"] < .5 < proportions["expanded"]})
    compare_expected(expected["factorial_districts"], all_districts, FACTOR_KEY+("district",),
                     ("total", "relative", "surge", "total_rank", "relative_rank"), "factorial district ranks")
    compare_expected(expected["factorial_cities"], summary, FACTOR_KEY,
                     FACTOR_METRICS+("wind_share",), "factorial city accounting")
    compare_expected(expected["factorial_pairs"], pairs, FACTOR_KEY[1:],
                     tags+("change_pp","crosses_half"), "matched native/expanded comparisons")
    totals = {str(year): sum(rec["crosses_half"] for rec in pairs if rec["start_year"] == year) for year in YEARS}
    if totals != expected["factorial_crossings"]:
        raise ValueError(f"Factorial half-share transition counts differ {totals}")
    return all_districts, summary, pairs, totals


def verify(root: Path, output: Path) -> dict:
    manifest = json.loads((root / "manifest.json").read_text("utf-8"))
    verify_files(root, manifest)
    cities, districts, defence, ranges, counts = verify_losses(root, manifest)
    expected = json.loads((root / "expected.json").read_text("utf-8"))
    compare_expected(expected["cities"], cities, KEY + ("start_year",),
                     VALUES + ("wind_share", "families"), "city annual losses")
    compare_expected(expected["districts"], districts, KEY + ("start_year", "district"),
                     VALUES + ("absolute_rank", "relative_rank"), "district annual losses")
    if "defence" in expected:
        compare_expected(expected["defence"], defence, KEY + ("start_year",),
                         ("total", "wind", "surge", "avoided_eal_cny_per_year",
                          "avoided_total_fraction", "avoided_surge_fraction"), "defence changes")
        compare_expected(expected["seed_ranges"], ranges, ("scenario", "start_year", "members"),
                         ("seeds", "above_half", "point_min", "point_max", "wind_share_mean",
                          "eal_mean_cny_per_year"), "catalogue seed ranges")
    monthly, endpoints = verify_indices(root) if manifest["has_indices"] else ([], [])
    if manifest["has_indices"]:
        compare_expected(expected["index_endpoints"], endpoints, PATH_TAG,
                         tuple(f"{name}_{line}" for name in SERIES for line in
                               ("p10", "p50", "p90", "from_2023_pct", "from_sameyear_pct")), "index endpoints")
        compare_expected(expected["index_monthly"],
                         [row for row in monthly if row["branch"] == "dynamic_ev"], PATH_TAG + ("month",),
                         tuple(f"{name}_p{p}" for name in SERIES for p in (10, 50, 90)), "index monthly")
        historical_cri = verify_historical_cri(root, expected["cri_history"])
    else:
        historical_cri = None
    output.mkdir(exist_ok=True, parents=True)
    if manifest.get("has_factorial", False):
        matched, city_check, pairs, crossings = verify_factorial(root, expected, districts)
        write_rows(output / "factorial_districts.csv", matched)
        write_rows(output / "factorial_city.csv", city_check)
        write_rows(output / "factorial_paired.csv", pairs)
        counts.update(factorial_district_rows=len(matched), factorial_city_rows=len(city_check),
                      factorial_pairs=len(pairs), factorial_native_to_expanded_crossings_by_start=crossings)
    write_rows(output / "city_annual_losses.csv", normalize_for_publication(cities))
    write_rows(output / "district_annual_losses_and_ranks.csv", normalize_for_publication(districts))
    write_rows(output / "defence_contrasts.csv", normalize_for_publication(defence))
    write_rows(output / "catalogue_seed_ranges.csv", ranges)
    write_rows(output / "monthly_index_quantiles.csv", monthly)
    if historical_cri is not None:
        shutil.copyfile(root / "data/cri_historical_components.csv.gz",
                        output / "historical_cri_components.csv.gz")
    index_cols = PATH_TAG + ("month",) + tuple(column for field in SERIES for column in
            (*(f"{field}_p{p}" for p in (10, 50, 90)), f"{field}_from_2023_pct", f"{field}_from_sameyear_pct"))
    write_rows(output / "index_endpoints.csv", [{field: row.get(field) for field in
                (*index_cols, "spearman_endpoint", "spearman_path_mean")} for row in endpoints])
    snapshot = [row for row in cities if row["method"] == "primary" and row["profile"] == PROFILES[0]
                and row["start_year"] == 1980 and (row["catalogue"] in ("native", "hourly") or
                (int(row["seed"]) == 54 and int(row["perturbed_members"]) == 10 and
                 row["scenario_id"] == "present_2023_baseline"))]
    summary = counts | {"status": "verified", "city_configurations_including_windows": len(cities),
                        "district_configurations_including_windows": len(districts),
                        "defence_configurations_including_windows": len(defence),
                        "index_quantile_sets": len(monthly), "index_endpoints": len(endpoints),
                        "primary_1980_2023_open_wind_shares": {row["catalogue"]: row["wind_share"] for row in snapshot},
                        "primary_1980_2023_open_wind_share_rounded_percent":
                            {row["catalogue"]: round(100*row["wind_share"]) for row in snapshot}}
    if historical_cri is not None:
        summary["historical_cri"] = historical_cri
        import runpy
        summary["additional_checks"]=runpy.run_path(str(root/"upgrade_public.py"))["run"](root,manifest,output)
    principal_cfg = {"method": "primary", "catalogue": "expanded", "seed": 54, "perturbed_members": 10,
                     "scenario_id": "present_2023_baseline", "start_year": 1945}
    matched_defence = [row for row in defence if all(row.get(column) == value
                                                 for column, value in principal_cfg.items())]
    if matched_defence:
        summary["main_defence"] = normalize_for_publication(matched_defence)
        summary["main_absolute_leaders"] = [{"district": row["district"], "profile": PROFILE_ID[row["profile"]],
                                              "annual_loss_2019_cny": row["total"]}
                                             for row in districts if row["absolute_rank"] == 1 and
                                             all(row.get(column) == value for column, value in principal_cfg.items())]
    origin_main = [row for row in endpoints if row["variant"] == "pure" and row["scenario"] == "ssp585"]
    if origin_main:
        summary["main_2050_index_endpoints"] = [{field: row[field] for field in (
            "scenario", "branch", "CCHI_p50", "CCHI_from_2023_pct", "CCHI_from_sameyear_pct")}
            for row in origin_main]
    (output / "verification.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", "utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary


def frame_csv_gzip(frame, path: Path) -> None:
    with path.open("wb") as source, gzip.GzipFile(filename="", fileobj=source, mode="wb",
                                                 compresslevel=6, mtime=0) as container:
        with io.TextIOWrapper(container, encoding="utf-8", newline="") as stream:
            frame.to_csv(stream, index=False, float_format="%.17g", lineterminator="\n")


def expected_author_losses(frame, district: bool):
    expected = []
    keys = list(KEY) + (["district"] if district else [])
    for year in YEARS:
        eligible = frame.loc[frame.parent_year.between(year, END)].copy()
        divisor = (eligible.perturbed_members + 1) * (END - year + 1)
        eligible.loc[:, list(VALUES[:4])] = eligible.loc[:, list(VALUES[:4])].div(divisor, axis=0)
        g = eligible.groupby(keys, sort=True, dropna=False)
        result = g[list(VALUES[:4])].sum()
        result["exposure"] = g.exposure.first()
        civil = result.reset_index()
        civil["start_year"] = year
        if district:
            civil["total_per_thousand"] = 1000.0 * civil.total / civil.exposure
            for metric, rank_col in (("total", "absolute_rank"), ("total_per_thousand", "relative_rank")):
                civil[rank_col] = civil.groupby(list(KEY))[metric].rank(method="min", ascending=False)
        else:
            civil["families"] = g.parent_event_key.nunique().to_numpy()
            civil["wind_share"] = (civil.wind / civil.total.replace(0., float("nan")))
        expected.extend(json.loads(civil.to_json(orient="records", double_precision=15)))
    return expected


def build_loss_case(work: Path, catalogue: str, staging: Path, smoke: bool):
    import numpy as np
    import pandas as pd

    data_path = staging / "data"
    events = pd.read_parquet(work / "loss" / f"event_{catalogue}.parquet")
    district = pd.read_parquet(work / "loss" / f"district_{catalogue}.parquet")
    district["district"] = district.district.map(DISTRICT_NAMES)
    configs = events[list(KEY)].drop_duplicates().sort_values(list(KEY)).reset_index(drop=True)
    configs["configuration"] = np.arange(len(configs))
    names = sorted(district.district.unique())
    if len(names) != 16:
        raise ValueError(f"{catalogue} contains {len(names)} district labels, expected all 16")
    if len(events) * len(names) != len(district):
        raise ValueError(f"Expected one row per event and district for {catalogue}")
    expected_cities = expected_author_losses(events, False) if smoke else []
    expected_districts = expected_author_losses(district, True) if smoke else []
    events = events.merge(configs, on=list(KEY), validate="many_to_one", sort=False)
    district = district.merge(configs, on=list(KEY), validate="many_to_one", sort=False)
    rows = ["configuration", "event_key"]
    events = events.sort_values(rows)
    district = district.sort_values(rows + ["district"])
    expected_names = np.tile(np.asarray(names), len(events))
    if not np.array_equal(expected_names, district.district) or not np.array_equal(
            events[rows].to_numpy(), district.iloc[::16][rows].to_numpy()):
        raise ValueError(f"{catalogue} has incomplete district/event coverage")
    values = district[list(VALUES)].to_numpy().reshape(len(events), len(names)*len(VALUES))
    block = pd.concat([events[rows].reset_index(drop=True), pd.DataFrame(values, columns=[
        f"{name}_{col}" for name in names for col in VALUES])], axis=1)
    event_path = data_path / f"{catalogue}_events.csv.gz"
    district_path = data_path / f"{catalogue}_districts.csv.gz"
    frame_csv_gzip(events[["configuration", *EVENT, *VALUES, *EXTRA]], event_path)
    frame_csv_gzip(block, district_path)
    result = {"name": catalogue, "event_path": event_path.relative_to(staging).as_posix(),
              "district_path": district_path.relative_to(staging).as_posix(),
              "members_per_family": int(events.perturbed_members.iloc[0]) + 1,
              "configurations": configs[list(KEY)].values.tolist(),
              "event_records": len(events), "district_event_records": len(district)}
    return result, names, expected_cities, expected_districts


def stage_indices(folder: Path, staging: Path, expected: dict) -> None:
    import pandas as pd

    month_paths = pd.read_parquet(folder / "audit_paths.parquet")
    endpoints = pd.read_csv(folder / "paired_endpoints.csv")
    all_endpoints = pd.read_csv(folder / "endpoints.csv")
    origin_fields = [*PATH_TAG, *(f"{label}_2023" for label in SERIES)]
    report_fields = [*PATH_TAG, *(f"{s}_{t}" for s in SERIES for t in
                                  ("p10", "p50", "p90", "from_2023_pct", "from_sameyear_pct"))]
    present = pd.concat([month_paths.loc[month_paths.month.eq(324), list(PATH_TAG)], endpoints[list(PATH_TAG)]])
    covered = all_endpoints.merge(present.drop_duplicates(), on=list(PATH_TAG), how="inner", validate="one_to_one")
    if len(covered) != len(present.drop_duplicates()):
        raise ValueError("At least one audited index endpoint is missing in the author summary")
    expected["index_endpoints"] = json.loads(covered[report_fields].to_json(orient="records", double_precision=15))
    # Use the table that feeds the manuscript. The fixed-drift branch exposes
    # only December path values, so its comparison is in index_endpoints.
    author_months = pd.read_csv(folder / "monthly_quantiles.csv", parse_dates=["date"])
    author_months["month"] = (author_months.date.dt.year - 2024) * 12 + author_months.date.dt.month
    wanted = month_paths.loc[month_paths.branch.eq("dynamic_ev"), [*PATH_TAG, "month"]].drop_duplicates()
    covered_months = author_months.merge(wanted, on=[*PATH_TAG, "month"], how="inner")
    monthly = covered_months.pivot(index=[*PATH_TAG, "month"], columns="index", values=["p10", "p50", "p90"])
    monthly.columns = [f"{label}_{quantile}" for quantile, label in monthly.columns]
    if len(monthly) != len(wanted):
        raise ValueError("Some month-path outputs have no author monthly index results")
    expected["index_monthly"] = json.loads(monthly.reset_index().to_json(orient="records", double_precision=15))
    frame_csv_gzip(month_paths[[*PATH_TAG, "month", "path", "CRI", "HSI"]], staging/"data/index_monthly_paths.csv.gz")
    frame_csv_gzip(endpoints[[*PATH_TAG, "path", "CRI_last", "HSI_last", "CRI_mean", "HSI_mean"]],
                   staging/"data/index_paired_endpoints.csv.gz")
    covered[origin_fields].to_csv(staging / "data/index_origin_2023.csv", index=False,
                                  float_format="%.17g", lineterminator="\n")
    historical = pd.read_csv(folder / "history_shapley_monthly.csv")
    historical = historical.loc[historical.branch.eq("dynamic_ev"), ["date", "CRI", "H", "E", "V", "D"]].copy()
    historical = historical.sort_values("date").reset_index(drop=True)
    if len(historical) != 367 or historical.iloc[0]["date"][:7] != "1993-06" or historical.iloc[-1]["date"][:7] != "2023-12":
        raise ValueError("Expected the complete June 1993–December 2023 dynamic CRI decomposition")
    frame_csv_gzip(historical, staging / "data/cri_historical_components.csv.gz")
    expected["cri_history"] = {"rows": len(historical), "start": "1993-06", "end": "2023-12",
                                "final": {key: float(historical.iloc[-1][key]) for key in ("CRI", "H", "E", "V", "D")}}


def stage_publication_tables(work: Path, expected: dict) -> None:
    import pandas as pd

    author = work / "tables"
    orig_profiles = {label: name for name, label in PROFILE_ID.items()}
    for key, filename in {"cities": "city", "districts": "district", "defence": "defence",
                          "seed_ranges": "seed_ranges"}.items():
        frame = pd.read_csv(author / f"{filename}.csv")
        if "profile" in frame.columns:
            frame = frame.rename(columns={"scenario": "scenario_id"})
            frame["profile"] = frame.profile.map(orig_profiles)
        expected[key] = json.loads(frame.to_json(orient="records", double_precision=15))


def stage_factorial(work: Path, staging: Path, expected: dict) -> None:
    import pandas as pd
    for stem, key in (("district", "factorial_districts"), ("city", "factorial_cities"),
                      ("paired", "factorial_pairs")):
        frame = pd.read_csv(work / "factorial" / f"{stem}.csv")
        frame["onset"] = frame.onset.astype(float)
        if stem == "district":
            frame[[*FACTOR_KEY, "district", "exposure", *FACTOR_METRICS[:3]]].to_csv(
                staging / "data/factorial_district.csv", index=False, float_format="%.17g", lineterminator="\n")
            frame = frame[[*FACTOR_KEY,"district","total","relative","surge","total_rank","relative_rank"]]
        if stem == "paired":
            expected["factorial_crossings"] = {str(year): int(value) for year, value in
                                               frame.groupby("start_year").crosses_half.sum().items()}
        expected[key] = json.loads(frame.to_json(orient="records", double_precision=15))


def build(work: Path, destination: Path, smoke: bool) -> None:
    staging = work / "reviewer_pack"
    staging.mkdir(exist_ok=True, parents=True)
    (staging / "data").mkdir(exist_ok=True)
    names = CATALOGUES[:2] if smoke else CATALOGUES
    manifest = {"catalogues": [], "has_indices": not smoke, "has_factorial": not smoke, "format_version": 2}
    expected = {"cities": [], "districts": []}
    for name in names:
        case, districts, cities, by_district = build_loss_case(work, name, staging, smoke)
        if manifest.setdefault("districts", districts) != districts:
            raise ValueError("Study district labels differ across catalogues")
        manifest["catalogues"].append(case)
        expected["cities"].extend(cities)
        expected["districts"].extend(by_district)
        print(f"Staged {name} with {case['event_records']:,} modelled events", flush=True)
    if not smoke:
        stage_publication_tables(work, expected)
        stage_factorial(work, staging, expected)
        stage_indices(work / "indices", staging, expected)
    (staging / "expected.json").write_text(json.dumps(expected, ensure_ascii=False, allow_nan=False), "utf-8")
    shutil.copyfile(Path(__file__), staging / "verify.py")
    data_files = [staging / row[key] for row in manifest["catalogues"] for key in ("event_path", "district_path")]
    if not smoke:
        data_files.extend(staging / "data" / filename for filename in
                          ("index_monthly_paths.csv.gz", "index_paired_endpoints.csv.gz", "index_origin_2023.csv",
                           "factorial_district.csv", "cri_historical_components.csv.gz"))
    if not smoke:
        import upgrade_public
        data_files.extend(upgrade_public.stage(ROOT,work,staging))
        manifest["format_version"]=3
        manifest["frequency_note"]="Archive frequency is 1/(81 * members per family). Annual losses use the parent window length (79, 44 or 29 years) and divide by member count."
    members = [*data_files, staging / "expected.json", staging / "verify.py"]
    manifest["files"] = [{"path": item.relative_to(staging).as_posix(), "bytes": item.stat().st_size,
                          "sha256": file_digest(item)} for item in members]
    (staging / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", "utf-8")
    readme = REVIEWER_README if not smoke else "# Draft verification for the native and hourly loss files.\n"
    (staging / "README.md").write_text(readme, "utf-8")
    members.extend([staging / "manifest.json", staging / "README.md"])
    destination.parent.mkdir(exist_ok=True, parents=True)
    temp_zip = destination.with_suffix(".zip.part")
    with zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for item in sorted(members):
            name = item.relative_to(staging).as_posix()
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_STORED if item.suffix == ".gz" else zipfile.ZIP_DEFLATED
            with item.open("rb") as source, archive.open(info, "w") as sink:
                shutil.copyfileobj(source, sink)
    temp_zip.replace(destination)
    print(f"{destination} ({destination.stat().st_size:,} bytes)", flush=True)


def test_archive(destination: Path, workspace: Path) -> None:
    workspace.mkdir(exist_ok=True, parents=True)
    disable_network = (
        "import runpy, sys\n"
        "def reject_network(event, details):\n"
        "    if event.startswith('socket.'):\n"
        "        raise OSError('Network disabled for reviewer verification')\n"
        "sys.addaudithook(reject_network)\n"
        "sys.argv = sys.argv[1:]\n"
        "runpy.run_path(sys.argv[0], run_name='__main__')\n"
    )
    result_dirs = []
    checks = []
    for relative in ("ascii", "中文 路径/较深 文件夹/审稿"):
        folder = workspace / relative
        with zipfile.ZipFile(destination) as archive:
            members = archive.namelist()
            assert all(not Path(member).is_absolute() and ".." not in Path(member).parts for member in members)
            archive.extractall(folder)
        output = folder / "recomputed"
        cwd = workspace if relative == "ascii" else folder
        command = [sys.executable, "-I", "-B", "-X", "utf8", "-c", disable_network,
                   str(folder / "verify.py"), "--output", str(output)]
        result = subprocess.run(command, cwd=cwd, check=True, capture_output=True, text=True, encoding="utf-8")
        result_dirs.append(output)
        checks.append({"path": relative, "status": "passed", "stdout": json.loads(result.stdout)})
    first, second = result_dirs
    names = sorted(item.name for item in first.iterdir() if item.is_file())
    same = {name: file_digest(first / name) for name in names}
    if any(file_digest(second / name) != digest for name, digest in same.items()):
        raise ValueError("Recomputed tables differ between relocated reviewer archive tests")
    corrupt_copy = workspace / "input-corruption-check"
    with zipfile.ZipFile(destination) as archive:
        archive.extractall(corrupt_copy)
    manifest = json.loads((corrupt_copy / "manifest.json").read_text("utf-8"))
    name = manifest["catalogues"][0]["event_path"]
    with (corrupt_copy / name).open("r+b") as stream:
        start = stream.read(1)
        stream.seek(0)
        stream.write(bytes([start[0] ^ 0x10]))
    failed = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", disable_network,
                             str(corrupt_copy / "verify.py")], cwd=workspace,
                            capture_output=True, text=True, encoding="utf-8")
    if failed.returncode == 0 or f"Invalid input {name}: expected SHA-256" not in failed.stderr:
        raise RuntimeError("The corrupt archival input was not flagged by its file name and checksum")
    result = {"archive_sha256": file_digest(destination), "relocated": checks, "identical_outputs": same,
              "corruption": {"path": name, "status": "flagged by file name and SHA-256"}}
    (workspace / "reviewer_verification_receipt.json").write_text(json.dumps(result, indent=2, ensure_ascii=False)
                                                               + "\n", "utf-8")
    print(f"Verified {len(names)} identical outputs from two locations and rejected corrupt {name}")


REVIEWER_README = """# Shanghai typhoon risk R05 reviewer reproduction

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
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    if Path(__file__).name == "verify.py":
        parser.add_argument("--output", type=Path, default=Path(__file__).parent / "recomputed")
        args = parser.parse_args()
        verify(Path(__file__).parent, args.output)
        import runpy
        root = Path(__file__).resolve().parent
        module = runpy.run_path(str(root / "river/verify_river.py"))
        table = module["report"]()
        assert json.loads(json.dumps(table)) == json.loads((root / "river/summary.json").read_text("utf8"))
        (args.output / "huangpu_U18.json").write_text(json.dumps(table, indent=2)+"\n", encoding="utf8")
        print("Verified Supplementary Table U18.", flush=True)
        allocation = runpy.run_path(str(root / "allocation/verify_allocation.py"))
        allocation["write"](args.output)
        print("Verified Supplementary Table U19.", flush=True)
        timing = runpy.run_path(str(root / "timing/verify_timing.py"))
        timing["write"](args.output)
        print("Verified Supplementary Table U20.", flush=True)
        pairing = runpy.run_path(str(root / "pairing/verify_pairing.py"))
        pairing["write"](args.output)
        print("Verified Supplementary Table U21.", flush=True)
        levels = runpy.run_path(str(root / "levels/verify_levels.py"))
        levels["write"](args.output)
        print("Verified Supplementary Table U22.", flush=True)
        transfer = runpy.run_path(str(root / "transfer/verify_transfer.py"))
        transfer["write"](args.output)
        print("Verified Supplementary Table U23.", flush=True)
        trace = runpy.run_path(str(root / "trace/verify_trace.py"))
        trace["write"](args.output)
        print("Verified Supplementary Table U24.", flush=True)
        trace = runpy.run_path(str(root / "drivers/verify_drivers.py"))
        trace["write"](args.output)
        print("Verified Supplementary Table U25.", flush=True)
        trace = runpy.run_path(str(root / "housing/verify_housing.py"))
        trace["write"](args.output)
        print("Verified Supplementary Table U26.", flush=True)
        trace = runpy.run_path(str(root / "dependence/verify_dependence.py"))
        trace["write"](args.output)
        print("Verified Supplementary Table U27.", flush=True)
        trace = runpy.run_path(str(root / "composite/verify_composite.py"))
        trace["write"](args.output)
        print("Verified Supplementary Table U28.", flush=True)
        trace = runpy.run_path(str(root / "interaction/verify_interaction.py"))
        trace["write"](args.output)
        print("Verified Supplementary Table U29.", flush=True)
        tide = runpy.run_path(str(root / "tide/verify_tide.py"))
        tide["write"](args.output)
        print("Verified Supplementary Table U30.", flush=True)
        offset = runpy.run_path(str(root / "offset/verify_offset.py"))
        offset["write"](args.output)
        print("Verified Supplementary Table U31.", flush=True)
        spec = runpy.run_path(str(root / "spec/verify_spec.py"))
        spec["write"](args.output)
        print("Verified Supplementary Tables U32 and U33.", flush=True)
        tables = runpy.run_path(str(root / "comparison/verify_tables.py"))
        tables["write"](args.output)
        print("Verified annual, event, score and stage tables.", flush=True)
        tables = runpy.run_path(str(root / "hydro/verify_hydro.py"))
        tables["write"](args.output)
        print("Verified water levels and paired tide controls.", flush=True)
        tables = runpy.run_path(str(root / "barriers/verify_barriers.py"))
        tables["write"](args.output)
        print("Verified barrier and background contrasts.", flush=True)
        tables = runpy.run_path(str(root / "selection/verify_selection.py"))
        tables["write"](args.output)
        print("Verified selection and leverage.", flush=True)
        tables = runpy.run_path(str(root / "portfolio/verify_portfolio.py"))
        tables["write"](args.output)
        print("Verified portfolio contrasts.", flush=True)
        tables = runpy.run_path(str(root / "damage/verify_damage.py"))
        tables["write"](args.output)
        print("Verified damage contrasts.", flush=True)
        tables = runpy.run_path(str(root / "validation/verify_validation.py"))
        tables["write"](args.output)
        print("Verified validation contrasts.", flush=True)
        tables = runpy.run_path(str(root / "channels/verify_channels.py"))
        tables["write"](args.output)
        print("Verified channels contrasts.", flush=True)
        tables = runpy.run_path(str(root / "influence/verify_influence.py"))
        tables["write"](args.output)
        print("Verified district wind cases and paired family omissions.", flush=True)
        tables = runpy.run_path(str(root / "synthesis/verify_synthesis.py"))
        tables["write"](args.output)
        print("Verified assumptions and conditional results.", flush=True)
    else:
        parser.add_argument("--work", type=Path, default=ROOT / "model_upgrade/run")
        parser.add_argument("--output", type=Path, default=ROOT /
                            "model_upgrade/edition/submission/R05_upgrade_reviewer_reproduction.zip")
        parser.add_argument("--smoke", action="store_true")
        parser.add_argument("--test", action="store_true")
        args = parser.parse_args()
        destination, work = args.output.resolve(), args.work.resolve()
        build(work, destination, args.smoke)
        if args.test:
            test_archive(destination, work / ("reviewer_smoke_test" if args.smoke else "reviewer_migration_tests"))


if __name__ == "__main__":
    main()
