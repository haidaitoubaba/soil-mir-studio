"""Measure the two opt-in, read-only local QC baselines."""
import hashlib
import json
import os
from pathlib import Path
from time import perf_counter

from soil_mir.qc import Criteria
from soil_mir.services.qc_manifest import detect_expected, resolve_groups
from soil_mir.services.spectral_qc import evaluate_batch, file_inventory, prepare_batch

ENVIRONMENT = "SOIL_MIR_V08_REAL_QC"
BATCHES = ("OPUS + PE raw test", "OPUS + PE raw + atmcorr test")


def source_hashes(directory):
    hashes = {}
    for path in sorted(directory.rglob("*")):
        if path.is_file():
            with path.open("rb") as stream:
                hashes[path.relative_to(directory).as_posix()] = hashlib.file_digest(
                    stream, "sha256"
                ).hexdigest()
    return hashes


def measure_batch(directory):
    before = source_hashes(directory)
    assert before, f"No files found in {directory}"
    try:
        started = perf_counter()
        names = [name for name, *_ in file_inventory(directory)]
        groups, _, _ = resolve_groups(names, "Auto")
        targets = {
            setting: guess.count for setting, guess in detect_expected(groups).items()
        }
        batch = prepare_batch(directory, expected=None, instrument_expected=targets)
        prepared = perf_counter()
        tables = evaluate_batch(batch, Criteria())
        evaluated = perf_counter()
    finally:
        assert source_hashes(directory) == before, f"Source SHA-256 changed in {directory}"

    overview = dict(tables["Overview"].itertuples(index=False, name=None))
    return {
        "batch": directory.name,
        "hashed_files": len(before),
        "sha256_unchanged": True,
        "expected_by_setting": targets,
        "overview": overview,
        "plan_completeness": tables["Sample QC"]["Plan completeness"].value_counts().to_dict(),
        "cross_setting_summary_rows": len(tables["Cross-setting summary"]),
        "cross_setting_comparison_rows": len(tables["Cross-setting QC"]),
        "prepare_ms": round(1000 * (prepared - started), 1),
        "evaluate_ms": round(1000 * (evaluated - prepared), 1),
        "total_ms": round(1000 * (evaluated - started), 1),
    }


def main():
    root = os.environ.get(ENVIRONMENT)
    if not root:
        print(f"Skipped. Set {ENVIRONMENT} to the parent directory of both local batches.")
        return
    for name in BATCHES:
        print(json.dumps(measure_batch(Path(root).expanduser() / name), ensure_ascii=False))


if __name__ == "__main__":
    main()
