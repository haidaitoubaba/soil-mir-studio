"""Starting a property over, and Auto Cleanup restarting manual work in its copy."""
import json

import numpy as np
import pandas as pd
import pytest

from soil_mir.cleanup.auto_cleanup import (
    has_manual_work, prepare_batch, review_options, run_batch,
)
from soil_mir.cleanup.desktop_session import DesktopReview
from soil_mir.cleanup.session_creation import initial_property


@pytest.fixture
def review(tmp_path):
    session = tmp_path / "session"
    session.mkdir()
    grid = np.linspace(4000., 600., 120)
    rng = np.random.default_rng(3)
    names = [f"S{sample}_{rep}.0" for sample in range(8) for rep in (1, 2)]
    spectra = {name: np.sin(grid / 300) + rng.normal(0, .05, grid.size) for name in names}
    frame = pd.DataFrame({
        "File Name": names, "Sample": [name.split("_")[0] for name in names],
        "Group": "G", "Reference Value": [float(name[1]) for name in names],
    })
    settings = {"exclude_co2": False, "transform": "none", "units": "%", "sg_window": 11,
                "sg_polyorder": 2}
    state = {
        "version": 1, "properties": {}, "history": [], "limit": "disable", "percent": 1.0,
    }
    for index, prop in enumerate(("TC", "TN")):
        state["properties"][prop] = initial_property(
            session, f"spectra_{index}.npz", frame, settings, spectra, grid)
    (session / "session.json").write_text(json.dumps(state), encoding="utf-8")
    return DesktopReview(str(session))


def act(review, kind, **fields):
    return review.apply({"kind": kind, "stage": fields.pop("stage", "PCA"),
                         "property": review.active, "revision": review.revision, **fields})


def test_start_over_returns_to_first_fit_and_can_be_undone(review):
    fresh = json.loads(json.dumps(review.state["properties"]["TC"]))
    assert not has_manual_work(review.state["properties"]["TC"])
    act(review, "exclude", files=["S0_1.0"], unit="sample", reason="spectral_quality")
    act(review, "refit")
    act(review, "finish")
    worked = review.state["properties"]["TC"]
    assert has_manual_work(worked) and worked["pca_round"] == 2

    message = act(review, "start-over")
    assert "started over" in message
    restarted = review.state["properties"]["TC"]
    for key in ("decisions", "pca_round", "pca_dirty", "pca_done", "halves", "diagnostics",
                "finished"):
        assert restarted[key] == fresh[key]
    assert np.allclose([row["scores"] for row in restarted["pca"]["rows"]],
                       [row["scores"] for row in fresh["pca"]["rows"]])
    assert restarted["archive"][-1]["label"] == "Before starting the property over (web)"
    assert not has_manual_work(restarted)
    assert review.state["properties"]["TN"]["pca_round"] == 1  # other properties untouched

    act(review, "undo")
    assert review.state["properties"]["TC"]["pca_round"] == 2


def test_auto_cleanup_offers_every_property_and_flags_manual_work(review, tmp_path):
    act(review, "exclude", files=["S0_1.0"], unit="sample", reason="spectral_quality")
    options = {item["property"]: item for item in review_options(review)}
    assert options["TC"]["manual"] and not options["TN"]["manual"]
    out = tmp_path / "out"
    out.mkdir()
    _, entries = prepare_batch(review, ["TC", "TN"], str(out))
    assert [row["status"] for row in entries] == ["queued", "queued"]


def test_auto_cleanup_copy_starts_manual_property_over_and_keeps_the_original(review, tmp_path):
    act(review, "exclude", files=["S0_1.0"], unit="sample", reason="spectral_quality")
    before = json.dumps(review.state["properties"]["TC"], sort_keys=True)
    out = tmp_path / "out"
    out.mkdir()
    parent, entries = prepare_batch(review, ["TC"], str(out))
    copy = run_batch(review, parent, entries, lambda _: None, lambda: False)
    row = next(item for item in copy.state["auto_cleanup"]["results"] if item["property"] == "TC")
    assert row["status"] == "completed", row
    done = copy.state["properties"]["TC"]
    assert not any(item["stage"] == "PCA" for item in done["decisions"].values())
    assert done["finished"] == {"A": True, "B": True}
    assert json.dumps(review.state["properties"]["TC"], sort_keys=True) == before
