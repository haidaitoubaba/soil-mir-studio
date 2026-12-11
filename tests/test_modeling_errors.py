from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from modeling_app import PAGE, button, checked_app
from soil_mir import ui_modeling_data, ui_modeling_errors, ui_modeling_train
from soil_mir.services.profiles import profile_directory, save_profile
from test_modeling_workbench import configure_training
from v08_baseline_data import paired_inputs


@pytest.fixture
def data_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    spectra, reference = paired_inputs(tmp_path / "inputs", ("STC",))
    paths = {"spectra": spectra, "reference": reference, "output": tmp_path / "results"}
    return AppTest.from_file(PAGE, default_timeout=30).run(), paths


def check_data(app, paths):
    for field, path in paths.items():
        app.text_input(key=f"_rc6_value_soil_mir_{field}_input").set_value(str(path))
    button(app, "Check data").click().run()


def assert_input_error(app, expected):
    assert not app.exception
    assert len(app.error) == 1 and expected in app.error[0].value
    assert all(block.label != "Technical details" for block in app.expander)


def assert_required_columns(message):
    for name in ("Sample", "File Name", "Reference Value"):
        assert f"**{name}**" in message
    assert "one worksheet per property" in message


@pytest.mark.parametrize(("source", "message"), [
    ("spectra", "The spectra source or a scan was not found"),
    ("reference", "The reference workbook was not found"),
])
def test_check_data_names_the_missing_input(data_entry, tmp_path, source, message):
    app, paths = data_entry
    paths[source] = tmp_path / "missing"
    check_data(app, paths)
    assert_input_error(app, message)
    if source == "reference":
        assert_required_columns(app.error[0].value)


@pytest.mark.parametrize(("case", "message"), [
    ("wrong_columns", "No property sheets with the required columns were found"),
    ("wrong_format", "The reference file could not be read as Excel"),
])
def test_check_data_explains_incompatible_workbook(data_entry, tmp_path, case, message):
    app, paths = data_entry
    wrong = tmp_path / "other_workbook.xlsx"
    if case == "wrong_columns":
        pd.DataFrame({"Sample": ["S01"], "Carbon": [1.2]}).to_excel(
            wrong, sheet_name="Carbon", index=False,
        )
    else:
        wrong.write_text("This is not an Excel workbook.")
    paths["reference"] = wrong
    check_data(app, paths)
    assert_input_error(app, message)
    assert_required_columns(app.error[0].value)
    assert "soil_mir_reference_excel" not in app.session_state


def test_check_data_explains_missing_spectra_and_unwritable_results(data_entry, tmp_path, monkeypatch):
    app, paths = data_entry
    spectra = paths["spectra"]
    empty = tmp_path / "empty"
    empty.mkdir()
    paths["spectra"] = empty
    check_data(app, paths)
    assert_input_error(app, "The folder contains no supported spectra")
    assert "wavenumber and absorbance" in app.error[0].value

    def reject_write(*args, **kwargs):
        raise PermissionError("read-only")

    paths["spectra"] = spectra
    paths["output"].mkdir()
    monkeypatch.setattr(ui_modeling_errors, "TemporaryFile", reject_write)
    check_data(app, paths)
    assert_input_error(app, "Choose a results folder you can write to")


def test_unexpected_check_data_error_keeps_diagnostics_collapsed(data_entry, monkeypatch):
    app, paths = data_entry

    def unexpected(*args, **kwargs):
        raise RuntimeError("example inspection failure")

    monkeypatch.setattr(ui_modeling_data, "inspect_spectra_directory", unexpected)
    check_data(app, paths)
    assert not app.exception
    assert app.error[0].value.startswith("Data could not be checked.")
    assert "example inspection failure" not in app.error[0].value
    details, = [block for block in app.expander if block.label == "Technical details"]
    assert not details.proto.expanded
    assert any("RuntimeError: example inspection failure" in item.value for item in details.code)


@pytest.mark.parametrize(("action", "message"), [
    ("Check only", "The reference workbook was not found"),
    ("Check and train", "The reference worksheet is missing columns File Name"),
])
def test_training_buttons_explain_reference_errors(tmp_path, monkeypatch, action, message):
    app = checked_app(tmp_path, monkeypatch, ("STC",))
    configure_training(app)
    workbook = Path(app.session_state["soil_mir_reference_excel"])
    if action == "Check only":
        workbook.unlink()
    else:
        pd.DataFrame({"Sample": ["S01"], "Reference Value": [1.2]}).to_excel(
            workbook, sheet_name="STC", index=False,
        )
    button(app, action).click().run()
    assert_input_error(app, message)
    assert_required_columns(app.error[0].value)
    assert "soil_mir_preflight_passed" not in app.session_state
    assert "soil_mir_active_validation_job" not in app.session_state


def test_unexpected_preflight_error_keeps_diagnostics_collapsed(tmp_path, monkeypatch):
    app = checked_app(tmp_path, monkeypatch, ("STC",))
    configure_training(app)

    def unexpected(*args, **kwargs):
        raise RuntimeError("example preflight failure")

    monkeypatch.setattr(ui_modeling_train, "load_calibration_dataset", unexpected)
    button(app, "Check only").click().run()
    assert not app.exception
    assert app.error[0].value.startswith("Preflight could not be completed.")
    details, = [block for block in app.expander if block.label == "Technical details"]
    assert not details.proto.expanded
    assert any("RuntimeError: example preflight failure" in item.value for item in details.code)


@pytest.mark.parametrize("settings", [None, {"soil_mir_wn_range": None}, {"soil_mir_max_rank": 1000}])
def test_bad_profile_is_rejected_before_it_can_change_settings(tmp_path, monkeypatch, settings):
    app = checked_app(tmp_path, monkeypatch, ("STC",))
    configure_training(app)
    results = tmp_path / "results"
    if settings is None:
        directory = profile_directory(results)
        directory.mkdir()
        (directory / "broken.json").write_text("This is not JSON.")
    else:
        save_profile(results, "broken", settings)
    app.run()
    button(app, "Load profile").click().run()
    assert_input_error(app, "Choose another saved profile")
    assert app.number_input(key="_rc6_cfg_cfg_max_rank").value == 2
    assert app.number_input(key="_rc6_cfg_cfg_wn_min").value == 600.0
    assert "modeling_profile_source" not in app.session_state
