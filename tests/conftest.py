import logging
import os

import pytest

os.environ.setdefault("MPLBACKEND", "Agg")

try:
    import matplotlib
except ImportError:
    pass
else:
    matplotlib.use("Agg")


@pytest.fixture(autouse=True)
def _tables_keep_one_type_per_column(caplog):
    """Fail when Streamlit has to coerce a displayed table column to text."""
    caplog.set_level(logging.INFO, logger="streamlit.dataframe_util")
    yield
    coerced = [r.getMessage() for r in caplog.records if "Arrow-incompatible" in r.getMessage()]
    assert not coerced, "Give each displayed table column one type:\n" + "\n".join(coerced)


def pytest_addoption(parser):
    parser.addoption(
        "--update-baseline", action="store_true",
        help="Explicitly record v0.8 scientific and UI baseline fixtures.",
    )
