"""Measure the shortest UI paths and QC sample switching with AppTest.

Run with PYTHONPATH=src. Each widget change, button click, or page navigation
counts as one action. Home rendering and automatic reruns/polls do not count.
Times cover AppTest server runs, not the browser, native dialogs, or file typing.
"""
import argparse
import json
import os
from pathlib import Path
from statistics import median, quantiles
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from measure_v08_real_qc import source_hashes
from soil_mir.services.local_paths import save_path_preferences
from soil_mir.services.model_catalog import list_model_catalog
from soil_mir.ui_navigation import section_key

# Reuse the same small, deterministic spectra as the scientific regression tests.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from v08_baseline_data import paired_inputs  # noqa: E402


class PathRun:
    def __init__(self):
        self.steps = []
        self.app = AppTest.from_file(ROOT / "app" / "Home.py", default_timeout=60)
        self.step("Render Home", self.app.run, actions=0)

    def step(self, label, operation, *, actions=1):
        start = perf_counter()
        operation()
        elapsed = (perf_counter() - start) * 1000
        self.steps.append({"step": label, "actions": actions, "ms": elapsed})
        assert not self.app.exception, (label, [str(item.value) for item in self.app.exception])
        assert not self.app.error, (label, [str(item.value) for item in self.app.error])

    def page(self, filename, label):
        self.step(label, lambda: self.app.switch_page(f"pages/{filename}").run())

    def button(self, label, *, key=None):
        button = self.app.button(key=key) if key else self.widget("button", label)
        assert not button.disabled, label
        self.step(label, lambda: button.click().run())

    def section(self, page, label):
        self.button(f"Open {label}", key=section_key(page, label))

    def widget(self, kind, label):
        choices = [widget for widget in getattr(self.app, kind) if widget.label == label]
        assert len(choices) == 1, (kind, label, len(choices))
        return choices[0]

    def set(self, kind, key, value, label=None):
        widget = getattr(self.app, kind)(key=key)
        self.step(label or widget.label, lambda: widget.set_value(value).run())


def qc_path(spectra):
    run = PathRun()
    run.page("1_Spectral_QC.py", "Open Spectral QC")
    run.set("text_input", "_rc6_value_qc_dir", str(spectra))
    run.button("Run QC")
    assert run.app.session_state["rc6_section_qc"] == "Samples"
    assert not run.app.session_state["rc6_qc_tables"]["Sample QC"].empty
    return run


def sample_switch_steps(run):
    start = len(run.steps)
    sample = run.app.selectbox(key="_rc6_value_qc_sample")
    groups = run.app.session_state["qc_data"].groups
    original = sample.value
    physical = groups[original][0].sample
    second = next(
        (name for name in sample.options if groups[name][0].sample != physical), None,
    )
    assert second is not None, "Switch timing requires two physical samples."
    for name in (second, original):
        run.set("selectbox", sample.key, name, "Switch sample")
        assert run.app.selectbox(key=sample.key).value == name
    return run.steps[start:]


def summarize_switches(trials, scan_count):
    times = [step["ms"] for trial in trials for step in trial]
    return {
        "scans": scan_count,
        "switches": len(times),
        "p50_ms": round(median(times), 1),
        "p95_ms": round(quantiles(times, n=100, method="inclusive")[94], 1),
        "max_ms": round(max(times), 1),
    }


def edit_training_cell(app, editor, row):
    # AppTest exposes the dataframe but has no editing method. Send the same
    # widget-state payload as a checkbox edit in the Streamlit data editor.
    from streamlit.proto.WidgetStates_pb2 import WidgetState

    states = app._tree.get_widget_states()
    widget = WidgetState()
    widget.id = editor.proto.id
    widget.string_value = json.dumps({"edited_rows": {row: {"Train": True}},
                                      "added_rows": [], "deleted_rows": []})
    states.widgets.append(widget)
    app._run(states)


def modeling_path(spectra, reference, output, *, restore_paths=False):
    run = PathRun()
    run.page("2_Modeling.py", "Open Modeling")
    if restore_paths:
        run.button("Use last-used paths")
    else:
        for field, path in (("spectra", spectra), ("reference", reference), ("output", output)):
            run.set("text_input", f"_rc6_value_soil_mir_{field}_input", str(path))
    run.button("Check data")
    assert run.app.session_state["rc6_section_modeling"] == "Properties"
    editor, = [node for node in run.app.dataframe if "Train" in node.value]
    row = editor.value.index[editor.value["Property"].eq("STC")][0]
    run.step("Tick STC for training", lambda: edit_training_cell(run.app, editor, int(row)))
    assert run.app.session_state["cfg_selected_properties"] == ["STC"]
    run.section("modeling", "Validation")
    run.set("multiselect", "_rc6_cfg_cfg_validation_methods", ["kfold"])
    run.button("Check and train")
    assert run.app.session_state["soil_mir_preflight_passed"]

    def wait_for_first_model():
        # AppTest has no browser timer. Wait for the real job, then let the
        # normal completion render open Results without user input.
        if "soil_mir_active_validation_job" in run.app.session_state:
            job = run.app.session_state["soil_mir_active_validation_job"]
            assert job.future.result(timeout=60)["status"] == "completed"

    run.step("Background validation", wait_for_first_model, actions=0)
    run.step("Open Results automatically", run.app.run, actions=0)
    assert run.app.session_state["soil_mir_last_run_outcome"]["status"] == "completed"
    result = run.app.session_state["soil_mir_results"]["STC::kfold"]
    assert Path(result["artifacts"]["model"]).is_file()
    return run


def prediction_path(spectra, library, model_path, output, *, catalog):
    run = PathRun()
    run.page("5_Predict.py", "Open Predict")
    if catalog:
        run.set("text_input", "_rc6_predict_path_rc6_predict_root_input", str(library))
        entry = next(item for item in list_model_catalog(library)
                     if Path(item["path"]).resolve() == model_path.resolve())
        for label, value in (
            ("Calibration run", entry["run_id"]), ("Soil property", entry["property"]),
            ("Validation method", entry["method"]), ("Model variant", entry["id"]),
        ):
            widget = run.widget("selectbox", label)
            run.set("selectbox", widget.key, value)
        run.button("Preview selected model")
        run.button("Use selected saved model")
    else:
        run.set("radio", "_rc6_value_predict_source", "Browse model file")
        run.set("text_input", "_rc6_predict_path_rc6_predict_manual_path", str(model_path))
        run.button("Preview selected model")
        run.button("Use selected model file")
    run.button("Continue to Input Data")
    run.set("text_input", "_rc6_predict_path_soil_mir_predict_spectra_input", str(spectra))
    run.set("radio", "_rc6_value_predict_mode", "Prediction only")
    run.section("predict", "Prediction")
    run.set("text_input", "_rc6_predict_path_soil_mir_predict_output_input", str(output))
    run.button("Run prediction")
    result = run.app.session_state["soil_mir_prediction_result"]
    assert run.app.session_state["rc6_section_predict"] == "Results"
    assert result["workbook_path"].is_file() and not result["sample_predictions"].empty
    return run


def summarize(trials):
    layout = [(step["step"], step["actions"]) for step in trials[0]]
    assert all([(step["step"], step["actions"]) for step in trial] == layout for trial in trials)
    return {
        "actions": sum(actions for _, actions in layout),
        "p50_ms": round(median(sum(step["ms"] for step in trial) for trial in trials), 1),
        "steps": [
            {"step": label, "actions": actions,
             "p50_ms": round(median(trial[index]["ms"] for trial in trials), 1)}
            for index, (label, actions) in enumerate(layout)
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spectra-dir", type=Path,
                        help="Optionally measure QC and sample switching on this local folder.")
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    local = args.spectra_dir.expanduser().resolve(strict=True) if args.spectra_dir else None
    trials = {name: [] for name in ("qc", "modeling", "modeling_last_used_paths", "results",
                                    "predict_file", "predict_catalog")}
    switches = {"samples": []}
    scan_counts = {}
    before = source_hashes(local) if local else None
    if local:
        trials["local_qc"] = []
        switches["local_samples"] = []

    # Initialize the plotting backend before isolating app preferences and caches.
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot  # noqa: F401

    with TemporaryDirectory(prefix="soil-mir-v08-") as tmp:
        root = Path(tmp).resolve()
        calibration, reference = paired_inputs(root / "calibration")
        external, _ = paired_inputs(root / "external")
        for index in range(args.repeats):
            iteration = root / str(index)
            home = iteration / "home"
            home.mkdir(parents=True)
            library = iteration / "library"
            library.mkdir()
            with patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)}):
                qc = qc_path(calibration)
                trials["qc"].append(qc.steps.copy())
                scan_counts["samples"] = len(qc.app.session_state["qc_data"].inventory)
                switches["samples"].append(sample_switch_steps(qc))
                modeling = modeling_path(calibration, reference, library)
                trials["modeling"].append(modeling.steps.copy())
                model = Path(modeling.app.session_state["soil_mir_results"]["STC::kfold"]
                             ["artifacts"]["model"])
                assert modeling.app.session_state["rc6_section_modeling"] == "Results"
                assert modeling.app.metric
                trials["results"].append(modeling.steps[-1:])
                for catalog, key in ((False, "predict_file"), (True, "predict_catalog")):
                    prediction = prediction_path(external, library, model, iteration / key,
                                                 catalog=catalog)
                    trials[key].append(prediction.steps)
                restored_library = iteration / "last_used_library"
                restored_library.mkdir()
                save_path_preferences(calibration, reference, restored_library)
                restored = modeling_path(calibration, reference, restored_library,
                                         restore_paths=True)
                trials["modeling_last_used_paths"].append(restored.steps.copy())
                if local:
                    qc = qc_path(local)
                    trials["local_qc"].append(qc.steps.copy())
                    scan_counts["local_samples"] = len(qc.app.session_state["qc_data"].inventory)
                    switches["local_samples"].append(sample_switch_steps(qc))

    if local:
        assert source_hashes(local) == before, "Source SHA-256 changed during the measurement."
    print(json.dumps({
        "repeats": args.repeats,
        **({"local_source_sha256_unchanged": True} if local
           else {"local_qc": "Skipped (no --spectra-dir)"}),
        **{name: summarize(runs) for name, runs in trials.items()},
        **{name: summarize_switches(runs, scan_counts[name]) for name, runs in switches.items()},
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
