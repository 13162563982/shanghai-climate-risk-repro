"""Build and check the aggregate-only Shanghai R06 reviewer archive.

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
        check_profiles(root,manifest)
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



def check_profiles(root,manifest):
    import csv,gzip,math
    from collections import defaultdict
    with (root/'validation/variants.csv').open(encoding='utf-8-sig') as f: controls=list(csv.DictReader(f))
    if len(controls)!=372:raise ValueError('U62: incomplete history')
    for cat,label,den in [('native','hist',1),('n10_s54','synth',11)]:
        group=next(c for c in manifest['catalogues'] if c['name']==cat)
        totals=defaultdict(float)
        with gzip.open(root/group['event_path'],'rt',encoding='utf-8-sig') as f:
            for row in csv.DictReader(f):
                cfg=group['configurations'][int(row['configuration'])]
                if cfg[3] in ('hist_replay','present_2023_baseline') and cfg[4]=='primary':
                    totals[int(row['year']),int(row['month']),cfg[5]]+=float(row['total'])/den
        for i,r in enumerate(controls):
            if r['date']!=f'{1993+i//12}-{i%12+1:02}-01':raise ValueError('U62 calendar mismatch')
            for short,prof in zip('ABC',['nodef','coastal_crest_only','full_defence']):
                if not math.isclose(totals[1993+i//12,i%12+1,prof],float(r[short+'_'+label]),rel_tol=1e-12,abs_tol=.0001):
                    raise ValueError('U62 event mismatch: '+label+short+' '+r['date'])
    print('U62 event histories aligned with 372 months and six series.',flush=True)

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    if Path(__file__).name == "verify.py":
        parser.add_argument("--output", type=Path, default=Path(__file__).parent / "recomputed")
        args = parser.parse_args()
        if not __debug__: raise RuntimeError("Run without -O to retain validation checks")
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
        subprocess.run([sys.executable,"-B",str(root/"district_age.py")],cwd=root,check=True)
        subprocess.run([sys.executable,"-B",str(root/"physics/verify.py")],cwd=root/"physics",check=True)
        subprocess.run([sys.executable,"-B",str(root/"indices/verify.py")],cwd=root/"indices",check=True)
        subprocess.run([sys.executable,"-B",str(root/"sources/verify.py")],cwd=root/"sources",check=True)

if __name__=="__main__":main()
