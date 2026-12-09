"""Record and compare v0.8 fixtures without hiding schema or ordering changes."""
import json
from numbers import Real

import numpy as np
import pandas as pd
import pytest

from v08_baseline_data import ROOT

FIXTURES = ROOT / "tests" / "fixtures" / "v08_baseline"


def _scalar(value):
    if pd.isna(value):
        return None
    if isinstance(value, np.generic):
        return value.item()
    return value


def frame_snapshot(frame):
    return {
        "columns": list(frame.columns),
        "rows": [[_scalar(value) for value in row]
                 for row in frame.itertuples(index=False, name=None)],
    }


def _format(value, depth=0):
    """Keep tabular fixture rows on one line for readable diffs."""
    pad = "  " * depth
    if isinstance(value, dict) and value:
        items = (f"{pad}  {json.dumps(key, ensure_ascii=False)}: {_format(item, depth + 1)}"
                 for key, item in value.items())
        return "{\n" + ",\n".join(items) + f"\n{pad}}}"
    if isinstance(value, list) and any(isinstance(item, (list, dict)) for item in value):
        items = (f"{pad}  {_format(item, depth + 1)}" for item in value)
        return "[\n" + ",\n".join(items) + f"\n{pad}]"
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def record(name, actual, *, indent=None):
    FIXTURES.mkdir(parents=True, exist_ok=True)
    payload = (_format(actual) if indent is None else
               json.dumps(actual, ensure_ascii=False, allow_nan=False, indent=indent))
    (FIXTURES / name).write_text(payload + "\n", encoding="utf-8")


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def assert_snapshot(request, name, actual):
    if request.config.getoption("--update-baseline"):
        record(name, actual)
    else:
        _compare(actual, load(name), name)


def _compare(actual, expected, where):
    if isinstance(expected, dict):
        assert isinstance(actual, dict), where
        assert actual.keys() == expected.keys(), where
        for key in expected:
            _compare(actual[key], expected[key], f"{where}/{key}")
    elif isinstance(expected, list):
        assert isinstance(actual, (list, tuple)), where
        assert len(actual) == len(expected), where
        for index, (new, old) in enumerate(zip(actual, expected)):
            _compare(new, old, f"{where}/{index}")
    elif isinstance(expected, bool):
        assert actual is expected, where
    elif type(expected) is int:
        assert isinstance(actual, Real) and not isinstance(actual, bool), where
        assert actual == expected, where
    elif isinstance(expected, float):
        assert isinstance(actual, Real) and not isinstance(actual, bool), where
        assert actual == pytest.approx(expected, rel=1e-8, abs=1e-10), (
            f"{where}: got {actual!r}, expected {expected!r}"
        )
    else:
        assert actual == expected, where
