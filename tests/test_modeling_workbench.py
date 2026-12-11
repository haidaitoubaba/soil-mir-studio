from concurrent.futures import Future
from pathlib import Path
from queue import Queue
from shutil import copyfile
from threading import Event
import warnings

import pytest
from streamlit.testing.v1 import AppTest

from modeling_app import HOME, button, checked_app, edit_properties, property_table, section
from soil_mir import ui_modeling_train
from soil_mir.cleanup.handoff import CleanupHandoff, file_sha256
from soil_mir.services.history import load_run_config
from soil_mir.services.profiles import load_profile, profile_directory
from soil_mir.services.run_control import ValidationJob
from soil_mir.services.run_execution import execute_validation_run
from test_v08_baseline_outputs import (
    calibration_run,  # noqa: F401
    modeling_snapshot,
)
from test_run_history import select_history_run
from v08_baseline_data import ROOT, paired_inputs
from v08_snapshot import _compare, load


def test_view_and_train_table_columns_are_independent(tmp_path, monkeypatch):
    app = checked_app(tmp_path, monkeypatch)
    table = property_table(app).value
    assert table["Property"].tolist() == ["STC", "STN"]
    assert not table[["View", "Train"]].any().any()

    edit_properties(app, {0: {"View": True}, 1: {"Train": True}})
    table = property_table(app).value
    assert table["View"].tolist() == [True, False]
    assert table["Train"].tolist() == [False, True]
    assert table.loc[0, "Unique samples"] > 0
    summary, = [item for item in app.caption if item.value == "0 sheets have issues."]
    details, = [item for item in app.expander if item.label == "Sheet details"]
    page = list(app.main)
    assert page.index(property_table(app)) < page.index(summary) < page.index(details)
    assert not details.proto.expanded

    for key, view, train in (
        ("data_properties_select_all", [True, True], [False, True]),
        ("cfg_selected_properties_False", [True, True], [False, False]),
        ("cfg_selected_properties_True", [True, True], [True, True]),
        ("data_properties_unselect_all", [False, False], [True, True]),
    ):
        app.button(key=key).click().run()
        table = property_table(app).value
        assert table["View"].tolist() == view
        assert table["Train"].tolist() == train
    section(app, "Validation")
    section(app, "Properties")
    assert property_table(app).value["Train"].tolist() == [True, True]


def test_data_more_options_preserves_cross_property_report(tmp_path, monkeypatch):
    app = checked_app(tmp_path, monkeypatch)
    app.button(key="data_properties_select_all").click().run()
    section(app, "Data")
    assert "More options (1 changed)" in {item.label for item in app.expander}
    button(app, "Run full data acceptance check").click().run()
    assert not app.exception and not app.error
    _, report = app.session_state["rc6_data_acceptance"]
    assert Path(report["report_path"]).is_file()
    assert not report["alignment"].empty
    assert app.session_state["cfg_selected_properties"] == []


def configure_training(app, properties=("STC",), *, window=None):
    app.multiselect(key="_rc6_cfg_cfg_selected_properties").set_value(list(properties)).run()
    section(app, "Validation")
    assert app.multiselect(key="_rc6_cfg_cfg_validation_methods").value == []
    app.multiselect(key="_rc6_cfg_cfg_validation_methods").set_value(["kfold"]).run()
    app.number_input(key="_rc6_cfg_cfg_internal_cv_folds").set_value(2)
    app.number_input(key="_rc6_cfg_cfg_outer_cv_folds").set_value(2).run()
    section(app, "Train")
    if window is not None:
        app.selectbox(key="_rc6_cfg_cfg_sg_window").set_value(window).run()
    app.multiselect(key="_rc6_cfg_cfg_preprocessing_methods").set_value(["Raw Spectra", "SNV"])
    app.number_input(key="_rc6_cfg_cfg_max_rank").set_value(2).run()


@pytest.fixture
def queued_jobs(monkeypatch):
    calls = []

    def start_job(**kwargs):
        job = ValidationJob(Future(), Event(), Queue())
        calls.append((job, kwargs))
        return job

    monkeypatch.setattr(ui_modeling_train, "start_validation_job", start_job)
    return calls


@pytest.mark.parametrize("action", ["Check only", "Check and train"])
def test_clean_preflight_starts_only_for_train(action, tmp_path, monkeypatch, queued_jobs):
    app = checked_app(tmp_path, monkeypatch)
    configure_training(app)
    button(app, action).click().run()
    assert not app.exception and not app.error
    assert app.session_state["soil_mir_preflight_passed"]
    assert app.session_state["soil_mir_preflight_signature"]
    assert not app.session_state["soil_mir_preflight_review"]
    assert len(queued_jobs) == (action == "Check and train")
    if action == "Check and train":
        assert queued_jobs[0][1]["properties"] == ["STC"]
    else:
        assert not list((tmp_path / "results").glob("*/Run_Config.json"))
        verdict, = [item for item in app.success if item.value.startswith("Preflight passed")]
        details, = [item for item in app.expander if item.label == "Check details"]
        table, = details.dataframe
        assert table.value["Status"].tolist() == ["Pass"]
        assert not details.proto.expanded
        page = list(app.main)
        assert page.index(verdict) < page.index(button(app, "Check and train")) < page.index(table)


@pytest.mark.parametrize("reason", ["filter", "warning"])
def test_train_waits_for_exclusions_or_warnings(reason, tmp_path, monkeypatch, queued_jobs):
    app = checked_app(tmp_path, monkeypatch)
    configure_training(app)
    if reason == "filter":
        app.text_input(key="_rc6_cfg_ref_min_STC").set_value("2").run()
        expected = "Reference filter excluded"
    else:
        preflight = ui_modeling_train.preflight_validation_methods

        def with_warning(*args, **kwargs):
            warnings.warn("Review the example spectra", UserWarning)
            return preflight(*args, **kwargs)

        monkeypatch.setattr(ui_modeling_train, "preflight_validation_methods", with_warning)
        expected = "Review the example spectra"

    button(app, "Check and train").click().run()
    assert not app.exception and not app.error
    assert app.session_state["soil_mir_preflight_passed"]
    assert not queued_jobs
    assert app.session_state["rc6_section_modeling"] == "Train"
    warning = next(row for row in app.warning if expected in row.value)
    details, = [item for item in app.expander if item.label == "Check details"]
    page = list(app.main)
    assert page.index(warning) < page.index(button(app, "Continue training")) < page.index(details)
    button(app, "Go back").click().run()
    assert app.session_state["rc6_section_modeling"] == "Data"
    assert not queued_jobs
    section(app, "Train")
    button(app, "Check and train").click().run()
    button(app, "Continue training").click().run()
    assert not app.exception and not app.error
    assert len(queued_jobs) == 1


def test_failed_preflight_never_starts_and_changes_expire_confirmation(
    tmp_path, monkeypatch, queued_jobs,
):
    app = checked_app(tmp_path, monkeypatch)
    configure_training(app)
    app.text_input(key="_rc6_cfg_ref_min_STC").set_value("1000").run()
    button(app, "Check and train").click().run()
    assert any("no rows inside" in message.value for message in app.error)
    assert not queued_jobs
    app.text_input(key="_rc6_cfg_ref_min_STC").set_value("2").run()
    button(app, "Check and train").click().run()
    assert button(app, "Continue training")

    # Changes on disk are detected even if the user clicks the old button immediately.
    workbook = Path(app.session_state["soil_mir_reference_excel"])
    workbook.write_bytes(workbook.read_bytes() + b" ")
    button(app, "Continue training").click().run()
    assert not queued_jobs
    assert all(item.label != "Continue training" for item in app.button)


def test_profiles_save_load_legacy_and_confirm_delete(tmp_path, monkeypatch):
    app = checked_app(tmp_path, monkeypatch)
    configure_training(app)
    profiles = profile_directory(tmp_path / "results")
    profiles.mkdir()
    legacy = profiles / "legacy-main.json"
    copyfile(ROOT / "tests/fixtures/v08_legacy_profile.json", legacy)
    app.run()
    button(app, "Load profile").click().run()
    assert app.number_input(key="_rc6_cfg_cfg_wn_min").value == 650.0
    assert app.number_input(key="_rc6_cfg_cfg_wn_max").value == 3900.0
    assert app.multiselect(key="_rc6_cfg_cfg_preprocessing_methods").value != ["Raw Spectra", "SNV"]
    assert any("Profile legacy-main" in item.value for item in app.markdown)
    section(app, "Validation")
    options, = [item for item in app.expander if item.label == "More options"]
    seed = app.number_input(key="_rc6_cfg_cfg_random_seed")
    assert seed.value == 91
    assert list(app.main).index(seed) < list(app.main).index(options)
    section(app, "Train")
    assert "Change settings (3 changed)" in {item.label for item in app.expander}
    app.number_input(key="_rc6_cfg_cfg_max_rank").set_value(3).run()
    next(item for item in app.text_input if item.label == "Profile name").set_value("Local test").run()
    button(app, "Save as profile").click().run()
    saved = profiles / "Local_test.json"
    assert load_profile(saved)["soil_mir_max_rank"] == 3
    assert load_profile(saved)["soil_mir_wn_range"] == [650.0, 3900.0]
    app.selectbox(key="configuration_profile_selector").set_value("Local_test").run()
    button(app, "Delete profile").click().run()
    assert saved.exists()
    button(app, "Cancel").click().run()
    assert saved.exists()
    button(app, "Delete profile").click().run()
    button(app, "Confirm delete").click().run()
    assert not saved.exists() and legacy.exists()
    assert not app.exception and not app.error


@pytest.mark.parametrize(("page", "target"), [
    ("2_Modeling", "Data"), ("1_Data", "Data"), ("2_Configuration", "Train"),
    ("3_Run", "Train"), ("4_Results", "Results"),
])
def test_modeling_entry_and_legacy_links(page, target):
    app = AppTest.from_file(HOME).run().switch_page(f"pages/{page}.py").run()
    assert not app.exception and not app.error
    assert app.title[0].value == "Modeling"
    assert app.session_state["rc6_section_modeling"] == target
    if target == "Results":
        assert app.session_state["rc6_section_modeling_results"] == "Overview"


def test_cleanup_and_frozen_qc_are_only_used_by_explicit_action(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    spectra, reference = paired_inputs(tmp_path / "export")
    app = AppTest.from_file(HOME).run().switch_page("pages/2_Modeling.py").run()
    app.session_state["cleanup_handoff"] = CleanupHandoff(
        spectra, reference, file_sha256(reference), (),
    )
    app.run()
    assert app.text_input(key="_rc6_value_soil_mir_spectra_input").value == ""
    button(app, "Choose a Cleanup export").click().run()
    assert not app.exception
    assert app.title[0].value == "Cleanup"

    # The explicit Use in PLSR action writes this existing handoff payload.
    app.session_state["cleanup_pending_handoff"] = app.session_state["cleanup_handoff"]
    app.run()
    assert not app.exception and app.session_state["rc6_section_modeling"] == "Data"
    assert app.text_input(key="_rc6_value_soil_mir_reference_input").value == str(reference)
    assert "soil_mir_reference_excel" not in app.session_state

    manifest = tmp_path / "frozen.json"
    manifest.write_text("{}")
    app.session_state["qc_config"] = (str(spectra),)
    app.session_state["qc_frozen"] = str(manifest)
    app.run()
    assert app.text_input(key="_rc6_run_qc_manifest").value == ""
    button(app, "Use current frozen selection").click().run()
    assert app.text_input(key="_rc6_run_qc_manifest").value == str(manifest)
    assert app.session_state["soil_mir_qc_manifest_path"] == str(manifest)


def open_history(app, section_name, run_dir):
    app.switch_page("pages/6_Run_History.py").run()
    button(app, "Use current project results").click().run()
    select_history_run(app, run_dir.name)
    section(app, section_name, "history")


def test_cancel_then_resume_from_history(tmp_path, monkeypatch):
    app = checked_app(tmp_path, monkeypatch, page=HOME)
    configure_training(app)
    calls = []

    def cancellable_job(**kwargs):
        job = ValidationJob(Future(), Event(), Queue())
        calls.append((job, kwargs))
        return job

    with monkeypatch.context() as patch:
        patch.setattr(ui_modeling_train, "start_validation_job", cancellable_job)
        button(app, "Check and train").click().run()
        job, kwargs = calls[0]
        button(app, "Cancel validation").click().run()
        assert job.cancel_requested
        job.future.set_result(execute_validation_run(**kwargs, cancel_event=job.cancel_event))
        app.run()

    outcome = app.session_state["soil_mir_last_run_outcome"]
    assert outcome["status"] == "cancelled"
    original = Path(outcome["run_dir"])
    assert (original / "Run_Config.json").is_file()
    assert outcome["pending"] == ["STC::kfold"]
    open_history(app, "Management", original)
    button(app, "Resume incomplete run").click().run()
    assert not app.exception and not app.error
    assert app.session_state["rc6_section_modeling"] == "Train"
    assert app.session_state["soil_mir_resume_run_dir"] == str(original)
    button(app, "Check and train").click().run()
    assert not app.exception and not app.error
    wait_for_training(app)
    assert app.session_state["soil_mir_last_run_dir"] == str(original)


def wait_for_training(app):
    if "soil_mir_active_validation_job" in app.session_state:
        app.session_state["soil_mir_active_validation_job"].future.result(timeout=60)
        app.run()
    outcome = app.session_state["soil_mir_last_run_outcome"]
    assert outcome["status"] == "completed", outcome
    assert app.session_state["rc6_section_modeling"] == "Results"
    assert not app.exception and not app.error


def test_open_previous_run_from_history_and_use_project_results_in_predict(calibration_run):
    _, results = calibration_run
    run_dir = Path(results["STC::kfold"]["artifacts"]["workbook"]).parents[2]
    app = AppTest.from_file(HOME, default_timeout=60)
    app.session_state["soil_mir_output_dir"] = str(run_dir.parent)
    app.run()
    open_history(app, "Run Details", run_dir)
    button(app, "Open this run in Results").click().run()
    assert not app.exception and not app.error
    assert app.session_state["rc6_section_modeling"] == "Results"
    assert app.session_state["soil_mir_last_run_dir"] == str(run_dir)
    assert {item.label for item in app.metric} >= {"R²", "RMSE"}
    assert sum(item.label == "R²" for item in app.metric) == 1
    section(app, "Diagnostics", "modeling_results")
    assert any(item.value == "Measured vs predicted" for item in app.subheader)
    section(app, "Rank & splits", "modeling_diagnostics")
    assert any(item.value == "Outer-split RMSE" for item in app.subheader)

    app.switch_page("pages/5_Predict.py").run()
    app.button(key="project_results_rc6_predict_root_input").click().run()
    assert not app.exception
    assert app.session_state["rc6_section_predict"] == "Model"
    assert app.text_input(key="_rc6_predict_path_rc6_predict_root_input").value == str(run_dir.parent)


def test_model_from_modeling_page_matches_frozen_baseline(tmp_path, monkeypatch):
    app = checked_app(tmp_path, monkeypatch)
    configure_training(app, ("STN", "STC"), window=9)
    app.number_input(key="_rc6_cfg_cfg_outer_n_jobs").set_value(1).run()
    section(app, "Validation")
    app.multiselect(key="_rc6_cfg_cfg_validation_methods").set_value(["kfold", "monte_carlo"]).run()
    app.number_input(key="_rc6_cfg_cfg_n_repeats").set_value(2)
    app.number_input(key="_rc6_cfg_cfg_validation_fraction").set_value(.25).run()
    app.multiselect(key="_rc6_cfg_cfg_validation_methods").set_value(["kfold"]).run()
    button(app, "Next: Train").click().run()
    assert app.session_state["rc6_section_modeling"] == "Train"
    assert "soil_mir_preflight_datasets" not in app.session_state
    assert not app.session_state.get("soil_mir_active_validation_job")
    button(app, "Check and train").click().run()
    assert not app.exception and not app.error
    datasets = app.session_state["soil_mir_preflight_datasets"]
    wait_for_training(app)
    run_dir = app.session_state["soil_mir_last_run_dir"]
    assert load_run_config(run_dir)["properties"] == ["STN", "STC"]
    results = app.session_state["soil_mir_results"]
    _compare(modeling_snapshot(datasets, results), load("modeling.json"), "modeling.json")
