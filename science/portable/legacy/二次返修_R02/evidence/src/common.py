"""Shared paths and origin checks for the R02 observation experiments."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import os
import time
import requests
import pandas as pd

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE.parents[1]
RAW = BASE / "raw"
OUT = BASE / "results"
STAGES = ROOT / "planner-executor-documentations/manifests"
for folder in (RAW, OUT):
    folder.mkdir(exist_ok=True, parents=True)


def digest(path, algo="sha256"):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, algo).hexdigest()


def write_json(path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf8")
    os.replace(tmp, path)


def fetch(url, path, expected_md5=None):
    """Use a complete local file when available. Verify publisher hash when supplied."""
    if not path.is_file() or (expected_md5 and digest(path, "md5") != expected_md5):
        path.parent.mkdir(parents=True, exist_ok=True)
        last = None
        for delay in (0, 2, 5):
            time.sleep(delay)
            try:
                with requests.get(url, timeout=(20, 90), stream=True) as response:
                    response.raise_for_status()
                    tmp = path.with_suffix(path.suffix + ".download")
                    with tmp.open("wb") as dst:
                        for block in response.iter_content(1024 * 1024):
                            dst.write(block)
                if expected_md5 and digest(tmp, "md5") != expected_md5:
                    raise ValueError(f"Provider checksum mismatch: {path.name}")
                os.replace(tmp, path)
                break
            except (OSError, requests.RequestException, ValueError) as exc:
                last = exc
        else:
            raise RuntimeError(f"Cannot obtain {url}: {last}")
    return dict(url=url, local_file=path.relative_to(BASE).as_posix(), bytes=path.stat().st_size,
                sha256=digest(path), publisher_md5=expected_md5 or "",
                verified_utc=datetime.now(timezone.utc).isoformat())


def table(name, records):
    frame = records if isinstance(records, pd.DataFrame) else pd.DataFrame(records)
    frame.to_csv(OUT / name, index=False, encoding="utf-8-sig", float_format="%.10g")
    return frame
