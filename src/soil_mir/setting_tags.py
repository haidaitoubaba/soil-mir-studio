"""Measurement setting labels and sample-backed filename tag detection."""
from collections import Counter, defaultdict
from dataclasses import replace

from soil_mir.qc import Scan

SETTING_SEPARATOR = " · "
BRUKER, PERKINELMER, CSV_SOURCE = "Bruker", "PerkinElmer", "CSV"
_INSTRUMENT_ORDER = {BRUKER: 0, PERKINELMER: 1, CSV_SOURCE: 2}


def setting_label(instrument: str, tag: str = "") -> str:
    return instrument + SETTING_SEPARATOR + tag if tag else instrument


def split_setting(label: str) -> tuple[str, str]:
    instrument, _, tag = label.partition(SETTING_SEPARATOR)
    return instrument, tag


def setting_sort_key(label: str) -> tuple:
    instrument, tag = split_setting(label)
    return (_INSTRUMENT_ORDER.get(instrument, 3), bool(tag), tag.casefold(), tag, instrument)


def _candidate(sample: str, bases: set[str]) -> tuple[str, str] | None:
    for i in range(len(sample) - 1, 0, -1):
        previous, current = sample[i - 1:i + 1]
        if current in "-_":
            tag = sample[i + 1:]
        elif ((previous.isdigit() and current.isalpha())
              or (previous.isalpha() and current.isdigit())):
            tag = sample[i:]
        else:
            continue
        base = sample[:i]
        if base in bases and any(c.isalpha() for c in tag):
            return base, tag
    return None


def detect_tags(groups: dict[str, list[Scan]], *, disabled=()) -> tuple[dict, dict]:
    """Infer tags only from exact, independently observed untagged sample names."""
    bases = set()
    candidates = {}
    for sample in sorted(groups, key=len):
        match = _candidate(sample, bases)
        scans = groups[sample]
        if match:
            candidates[sample] = match
        if any(not s.tag and (not match or s.rule == "CSV metadata") for s in scans):
            bases.add(sample)

    disabled = set(disabled)
    counts = Counter()
    regrouped = defaultdict(list)
    for sample, scans in groups.items():
        for scan in scans:
            if scan.tag:
                counts[scan.tag] += 1
            elif sample in candidates and scan.rule != "CSV metadata":
                base, tag = candidates[sample]
                counts[tag] += 1
                if tag not in disabled:
                    scan = replace(scan, sample=base, tag=tag)
            regrouped[scan.sample].append(scan)
    return dict(regrouped), dict(counts)
