import json
import os
from pathlib import Path

import joblib
import pandas as pd
from streamlit.testing.v1 import AppTest

from test_model_catalog import create_run
from test_run_history import select_history_run
from modeling_app import PAGE, section
from soil_mir.services.model_catalog import list_model_catalog
from v08_baseline_data import legacy_prediction_model


PAGES = Path(__file__).resolve().parents[1] / "app" / "pages"


def _widget(items, label):
    return next(item for item in items if item.label == label)


def test_predict_catalog_never_applies_implicit_model(tmp_path, monkeypatch):
    a, manifest = create_run(tmp_path, "a", "TC")
    create_run(tmp_path, "b", "TN")
    manifest["results"][0]["final_model"] = {"rank": 4, "preprocessing": "Raw Spectra"}
    manifest["final_refits"] = [{
        "property": "TC", "method": "kfold", "refit_tolerance_pct": 4,
        "artifacts": {"model": str(a / "model.joblib")},
        "final_model": {"rank": 2, "preprocessing": "SNV"},
    }]
    (a / "Run_Manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    from soil_mir import ui_models

    previews = []
    original = ui_models.preview_model

    def preview(*args, **kwargs):
        previews.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(ui_models, "preview_model", preview)
    app = AppTest.from_file(PAGES / "5_Predict.py", default_timeout=30)
    app.session_state["soil_mir_output_dir"] = str(tmp_path)
    app.run()
    assert not app.exception
    app.button(key="project_results_rc6_predict_root_input").click().run()
    catalog = _widget(app.selectbox, "Saved model")
    assert catalog.value is None
    assert any("SNV · rank 2 · R² 0.8 (source validation)" in label for label in catalog.options)
    entries = list_model_catalog(tmp_path)
    entry = next(item for item in entries if item["run_id"] == "a"
                 and item["model_role"] == "validated_final_model")
    catalog.set_value(entry["id"]).run()
    assert not app.exception
    assert not previews
    assert not app.session_state["soil_mir_predict_model_input"]
    _widget(app.button, "Preview selected model").click().run()
    assert len(previews) == 1
    confirm = _widget(app.button, "Use selected saved model")
    identity, = [item for item in app.markdown if item.value.startswith("**TC** ·")]
    assert "Rank 4" in identity.value and "Raw Spectra" in identity.value
    page = list(app.main)
    assert page.index(identity) < page.index(confirm)
    for title in ("Model metadata", "Historical validation performance"):
        details, = [item for item in app.expander if item.label == title]
        assert not details.proto.expanded and len(details.dataframe) == 1
        assert page.index(confirm) < page.index(details)
    _widget(app.button, "Use selected saved model").click().run()
    assert not app.exception
    assert app.session_state["soil_mir_predict_model_input"] == entry["path"]
    section(app, "Model", "predict")
    second = next(item for item in entries if item["run_id"] == "b")
    _widget(app.selectbox, "Saved model").set_value(second["id"]).run()
    assert not app.exception
    assert not app.session_state["soil_mir_predict_model_input"]
    assert len(previews) == 1


def test_predict_model_confirmation_expires_when_bytes_change(tmp_path):
    model = legacy_prediction_model(tmp_path / "Final_Model.joblib")
    app = AppTest.from_file(PAGES / "5_Predict.py", default_timeout=30).run()
    app.radio(key="_rc6_value_predict_source").set_value("Browse model file").run()
    app.text_input(key="_rc6_predict_path_rc6_predict_manual_path").set_value(str(model)).run()

    def replace_rank(rank):
        stamp = model.stat()
        bundle = joblib.load(model)
        bundle["selected_rank"] = rank
        joblib.dump(bundle, model)
        os.utime(model, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        assert model.stat().st_size == stamp.st_size

    _widget(app.button, "Preview selected model").click().run()
    replace_rank(1)
    _widget(app.button, "Use selected model file").click().run()
    assert not app.exception
    assert not app.session_state["soil_mir_predict_model_input"]
    assert all(item.label != "Use selected model file" for item in app.button)
    _widget(app.button, "Preview selected model").click().run()
    _widget(app.button, "Use selected model file").click().run()
    assert app.session_state["rc6_section_predict"] == "Input and run"
    replace_rank(2)
    app.run()
    assert not app.exception
    assert not app.session_state["soil_mir_predict_model_input"]
    assert "rc6_predict_preview" not in app.session_state
    assert all(item.label != "Run prediction" for item in app.button)


def test_history_handoff_only_reuses_an_explicit_model_preview(tmp_path, monkeypatch):
    root = tmp_path / "results"
    root.mkdir()
    run, _ = create_run(root, "calibration", "TC")
    entry, = list_model_catalog(root)
    from soil_mir import ui_models

    calls = []
    original = ui_models.preview_model

    def preview(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(ui_models, "preview_model", preview)
    home = PAGES.parent / "Home.py"
    pending = AppTest.from_file(home, default_timeout=30).run()
    pending.session_state["rc6_predict_incoming"] = True
    pending.session_state["rc6_predict_root"] = str(root)
    pending.session_state["soil_mir_predict_selected_history_model"] = entry
    pending.session_state["soil_mir_predict_model_input"] = entry["path"]
    pending.switch_page("pages/5_Predict.py").run()
    assert not pending.exception and not calls
    assert not pending.session_state["soil_mir_predict_model_input"]

    app = AppTest.from_file(home, default_timeout=30).run()
    app.session_state["soil_mir_spectra_dir"] = "/training/spectra"
    app.session_state["soil_mir_reference_excel"] = "/training/reference.xlsx"
    app.switch_page("pages/6_Run_History.py").run()
    app.text_input(key="_rc6_value_history_root").set_value(str(root)).run()
    select_history_run(app, run.name)
    section(app, "Saved Models", "history")
    _widget(app.selectbox, "Soil property").set_value("TC").run()
    _widget(app.selectbox, "Validation method").set_value("kfold").run()
    _widget(app.selectbox, "Model variant").set_value(entry["id"]).run()
    _widget(app.button, "Preview selected model").click().run()
    _widget(app.button, "Use selected model in Predict").click().run()
    assert not app.exception and not app.error
    assert len(calls) == 1
    assert app.session_state["soil_mir_predict_model_input"] == entry["path"]
    section(app, "Input and run", "predict")
    for key in ("soil_mir_predict_spectra_input", "soil_mir_predict_reference_input"):
        assert not app.text_input(key=f"_rc6_predict_path_{key}").value


def test_results_overview_metrics_follow_selected_property(tmp_path):
    def result(prop, score):
        return {
            "property": prop, "method": "kfold",
            "summary": pd.DataFrame({
                "Metric": ["R2", "RMSE", "RPIQ", "Bias"],
                "Value": [score, 1., 2., 0.],
            }),
            "final_settings": {"Preprocessing": "Raw", "Region": "Full", "Rank": 2},
            "unique_validation_samples": 20, "elapsed_seconds": 1.,
        }
    app = AppTest.from_file(PAGE, default_timeout=30)
    app.session_state["soil_mir_results"] = {
        "TC::kfold": result("TC", .8), "TN::kfold": result("TN", .5)
    }
    app.session_state["soil_mir_last_run_dir"] = str(tmp_path)
    app.run()
    assert not app.exception
    section(app, "Results")
    assert _widget(app.metric, "R²").value == "0.800"
    _widget(app.selectbox, "Soil property").set_value("TN").run()
    assert not app.exception
    assert _widget(app.metric, "R²").value == "0.500"
