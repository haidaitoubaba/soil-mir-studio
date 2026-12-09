import base64
from pathlib import Path
from types import SimpleNamespace

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from soil_mir.services import projects
from soil_mir.services.local_paths import load_path_preferences, save_path_preferences
from soil_mir.ui_navigation import section_key
from v08_baseline_data import ROOT, external_prediction_inputs, legacy_prediction_model


HOME = ROOT / "app" / "Home.py"
PAGES = {
    "qc": "pages/1_Spectral_QC.py",
    "cleanup": "pages/1_Cleanup.py",
    "modeling": "pages/2_Modeling.py",
    "predict": "pages/5_Predict.py",
    "history": "pages/6_Run_History.py",
}
OUTPUTS = {
    "qc": ("_rc6_value_qc_output", "Spectral_QC"),
    "modeling": ("_rc6_value_soil_mir_output_input", "Results"),
    "predict": ("_rc6_predict_path_rc6_predict_root_input", "Results"),
    "history": ("_rc6_value_history_root", "Results"),
}
PREDICTION_OUTPUT = "_rc6_predict_path_soil_mir_predict_output_input"


@pytest.fixture
def project_settings(tmp_path, monkeypatch):
    home = tmp_path / "home"
    documents = tmp_path / "Redirected Documents"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(projects, "documents_directory", lambda: documents)
    return home, documents


def visit(app, page):
    app.switch_page(PAGES[page]).run()
    assert not app.exception


def action(app, label, *, key=None):
    button = app.button(key=key) if key else next(
        item for item in app.button if item.label == label
    )
    assert not button.disabled
    button.click().run()
    assert not app.exception


def make_project(app, name):
    app.text_input(key="new_project_name").set_value(name).run()
    action(app, "Create project")
    return Path(app.session_state["soil_mir_project"])


def use_prediction_model(app, model):
    visit(app, "predict")
    app.radio(key="_rc6_value_predict_source").set_value("Browse model file").run()
    app.text_input(key="_rc6_predict_path_rc6_predict_manual_path").set_value(str(model)).run()
    action(app, "Preview selected model")
    action(app, "Use selected model file")


def test_no_project_keeps_existing_page_defaults(project_settings, tmp_path, monkeypatch):
    payloads = []
    monkeypatch.setattr(st.components.v2, "component", lambda *args, **kwargs:
                        lambda *, data, **callbacks: payloads.append(data))
    app = AppTest.from_file(HOME).run()
    assert not app.subheader
    assert "soil_mir_project" not in app.session_state
    for label in ("Check spectra (QC)", "Clean up data", "Build a model", "Predict"):
        assert any(item.label.endswith(label) for item in app.button)
    app.button(key="home_modeling").click().run()
    assert app.title[0].value == "Modeling"
    app.button(key=section_key("modeling", "Validation")).click().run()
    app.switch_page("Home.py").run()
    app.button(key="home_modeling").click().run()
    assert app.session_state["rc6_section_modeling"] == "Validation"
    app.button(key=section_key("modeling", "Data")).click().run()
    for page, (key, _) in OUTPUTS.items():
        visit(app, page)
        assert app.text_input(key=key).value == ""
    visit(app, "qc")
    source = tmp_path / "inputs" / "spectra"
    source.mkdir(parents=True)
    app.text_input(key="_rc6_value_qc_dir").set_value(str(source)).run()
    assert app.text_input(key=OUTPUTS["qc"][0]).value == str(source.parent / "Spectral_QC")
    visit(app, "cleanup")
    assert payloads[-1]["projectOutput"] == ""
    assert payloads[-1]["pathDrafts"] == {}
    for page in ("predict", "history"):
        visit(app, page)
        button, = [item for item in app.button if item.label == "Use current project results"]
        assert button.disabled
    use_prediction_model(app, legacy_prediction_model(tmp_path / "model.joblib"))
    assert app.text_input(key=PREDICTION_OUTPUT).value == ""
    assert app.button(key="project_results_soil_mir_predict_output_input").disabled
    assert not project_settings[1].exists()


def test_create_and_open_projects_and_keep_manual_paths(project_settings, tmp_path, monkeypatch):
    home, documents = project_settings
    payloads = []
    monkeypatch.setattr(st.components.v2, "component", lambda *args, **kwargs:
                        lambda *, data, **callbacks: payloads.append(data))
    app = AppTest.from_file(HOME).run()
    first = make_project(app, "Spring samples")
    assert first == documents / "Soil MIR Studio" / "Projects" / "Spring samples"
    assert all((first / folder).is_dir() for folder in projects.PROJECT_FOLDERS.values())
    for page, (key, folder) in OUTPUTS.items():
        visit(app, page)
        assert app.text_input(key=key).value == str(first / folder)
    visit(app, "cleanup")
    assert payloads[-1]["projectOutput"] == str(first / "Cleanup")

    manual = tmp_path / "manual output"
    manual.mkdir()
    for page in ("qc", "modeling", "history"):
        visit(app, page)
        app.text_input(key=OUTPUTS[page][0]).set_value(str(manual)).run()
    app.session_state["cleanup_path_drafts"] = {"newSession": {"output": str(manual)}}
    app.switch_page("Home.py").run()
    action(app, "Close project")
    visit(app, "predict")
    assert app.text_input(key=OUTPUTS["predict"][0]).value == ""

    second = tmp_path / "Opened project"
    second.mkdir()
    app.session_state["soil_mir_output_dir"] = str(tmp_path / "earlier modeling results")
    app.switch_page("Home.py").run()
    app.text_input(key="open_project_path").set_value(str(second)).run()
    action(app, "Open project")
    assert projects.recent_projects() == [str(second), str(first)]
    assert (home / ".soil_mir_app" / "projects.json").is_file()
    for page in ("qc", "modeling", "history"):
        visit(app, page)
        assert app.text_input(key=OUTPUTS[page][0]).value == str(manual)
    action(app, "Use current project results")
    assert app.text_input(key=OUTPUTS["history"][0]).value == str(second / "Results")
    visit(app, "predict")
    assert app.text_input(key=OUTPUTS["predict"][0]).value == str(second / "Results")
    app.text_input(key=OUTPUTS["predict"][0]).set_value(str(manual)).run()
    action(app, "Use current project results")
    assert app.text_input(key=OUTPUTS["predict"][0]).value == str(second / "Results")
    visit(app, "cleanup")
    assert payloads[-1]["projectOutput"] == str(second / "Cleanup")
    assert payloads[-1]["pathDrafts"]["newSession"]["output"] == str(manual)
    reopened = AppTest.from_file(HOME).run()
    action(reopened, "Spring samples", key="recent_project_1")
    assert reopened.session_state["soil_mir_project"] == str(first)
    assert projects.recent_projects() == [str(first), str(second)]


@pytest.mark.parametrize("with_project", [False, True])
def test_workflow_pages_show_effective_local_locations(
    project_settings, tmp_path, monkeypatch, with_project,
):
    monkeypatch.setattr(st.components.v2, "component",
                        lambda *args, **kwargs: lambda **kwargs: None)
    app = AppTest.from_file(HOME, default_timeout=60).run()
    project = make_project(app, "Locations") if with_project else None
    source = tmp_path / "spectra"
    source.mkdir()
    results = project / "Results" if project else tmp_path / "results"
    results.mkdir(exist_ok=True)

    def caption(label, path):
        assert f"{label} · {path.resolve()}" in {item.value for item in app.caption}

    visit(app, "qc")
    app.text_input(key="_rc6_value_qc_dir").set_value(str(source)).run()
    caption("QC reports and snapshots", project / "Spectral_QC" if project
            else source.parent / "Spectral_QC")

    visit(app, "modeling")
    if not project:
        app.text_input(key=OUTPUTS["modeling"][0]).set_value(str(results)).run()
    caption("Modeling results", results)
    visit(app, "history")
    if not project:
        app.text_input(key=OUTPUTS["history"][0]).set_value(str(results)).run()
    caption("Run History results", results)

    session_parent = tmp_path / "cleanup sessions"
    session_parent.mkdir()
    app.session_state["cleanup_desktop"] = SimpleNamespace(
        source=session_parent / "Session", suggested_path=session_parent / "Session copy",
        state={"source": str(tmp_path / "reference.xlsx"), "properties": {}},
        revision=0, export_revision=None, workbench_data=lambda notice: {"mode": "desktop"},
    )
    visit(app, "cleanup")
    if project:
        caption("Cleaned dataset output", project / "Cleanup")
        caption("Review Excel output", project / "Cleanup")
    else:
        caption("Suggested cleaned dataset output", session_parent)
        caption("Suggested review Excel output", session_parent)
    app.session_state["cleanup_path_drafts"] = {"dialogs": {
        "export-cleaned": str(results), "export-review": str(results / "review.xlsx"),
    }}
    app.run()
    caption("Cleaned dataset output", results)
    caption("Review Excel output", results)

    use_prediction_model(app, legacy_prediction_model(tmp_path / "locations.joblib"))
    if project:
        caption("Prediction workbooks", results / "predictions")
        caption("Prediction cache", results / ".soil_mir_cache")
    else:
        caption("Prediction cache", project_settings[0] / ".soil_mir_app" / "prediction_cache")
    manual = tmp_path / "manual predictions"
    app.text_input(key=PREDICTION_OUTPUT).set_value(str(manual)).run()
    caption("Prediction workbooks", manual / "predictions")
    caption("Prediction cache", manual / ".soil_mir_cache")
    assert not manual.exists()
    assert not app.exception


def test_prediction_writes_in_project_leaf_and_respects_manual_output(project_settings, tmp_path):
    spectra, reference = external_prediction_inputs(tmp_path / "external", upper_gap=0.0)
    app = AppTest.from_file(HOME, default_timeout=60).run()
    project = make_project(app, "Prediction")
    app.session_state["soil_mir_spectra_dir"] = str(tmp_path / "training spectra")
    app.session_state["soil_mir_reference_excel"] = str(tmp_path / "training reference.xlsx")
    app.session_state["soil_mir_output_dir"] = str(tmp_path / "training results")
    use_prediction_model(app, legacy_prediction_model(tmp_path / "model.joblib"))

    spectra_input = "_rc6_predict_path_soil_mir_predict_spectra_input"
    reference_input = "_rc6_predict_path_soil_mir_predict_reference_input"
    assert app.text_input(key=spectra_input).value == ""
    assert app.text_input(key=reference_input).value == ""
    workbook_folder = project / "Results" / "predictions"
    assert app.text_input(key=PREDICTION_OUTPUT).value == str(workbook_folder)
    app.text_input(key=spectra_input).set_value(str(spectra)).run()
    app.text_input(key=reference_input).set_value(str(reference)).run()
    app.selectbox(key="_rc6_value_predict_reference_sheet").set_value("STC").run()

    manual = tmp_path / "manual"
    app.text_input(key=PREDICTION_OUTPUT).set_value(str(spectra)).run()
    assert any("outside the original spectra folder" in item.value for item in app.warning)
    assert next(item for item in app.button if item.label == "Run prediction").disabled
    assert not (spectra / "predictions").exists()
    blocked = tmp_path / "already a file"
    blocked.touch()
    app.text_input(key=PREDICTION_OUTPUT).set_value(str(blocked)).run()
    assert any("Choose an output folder you can write to." in item.value
               for item in app.warning)
    app.text_input(key=PREDICTION_OUTPUT).set_value(str(manual)).run()
    action(app, "Run prediction")
    result = app.session_state["soil_mir_prediction_result"]
    assert result["workbook_path"].parent == manual / "predictions"
    assert result["workbook_path"].is_file()

    app.session_state["rc6_requested_section_predict"] = "Input and run"
    app.run()
    action(app, "Use current project results")
    assert app.text_input(key=PREDICTION_OUTPUT).value == str(workbook_folder)
    action(app, "Run prediction")
    project_result = app.session_state["soil_mir_prediction_result"]
    assert project_result["workbook_path"].parent == workbook_folder
    assert project_result["workbook_path"].is_file()


def test_unwritable_output_shows_warning(project_settings, tmp_path, monkeypatch):
    app = AppTest.from_file(HOME).run()
    project = make_project(app, "Permissions")

    def denied(*args, **kwargs):
        assert Path(kwargs["dir"]).is_relative_to(project)
        raise PermissionError("read-only volume")

    monkeypatch.setattr(projects, "TemporaryFile", denied)
    for page in ("modeling", "qc", "cleanup", "history"):
        visit(app, page)
        assert any("Choose an output folder you can write to." in item.value
                   for item in app.warning)
    visit(app, "modeling")
    assert next(item for item in app.button if item.label == "Check data").disabled


def test_recent_list_uses_existing_configuration_directory(project_settings, tmp_path):
    home, _ = project_settings
    save_path_preferences(tmp_path / "spectra", tmp_path / "ref.xlsx", tmp_path / "results")
    original = load_path_preferences()
    config = home / ".soil_mir_app" / "projects.json"
    config.write_text("{bad json", encoding="utf-8")
    assert projects.recent_projects() == []
    root = projects.prepare_project("Season 2", create=True)
    projects.remember_project(root)
    projects.remember_project(root)
    assert projects.recent_projects() == [str(root)]
    assert load_path_preferences() == original
    assert not list(root.glob("*.json"))


def test_windows_uses_redirected_documents_from_platform_api(tmp_path, monkeypatch):
    document_folder = tmp_path / "OneDrive" / "文档"

    def run(command, **kwargs):
        assert command[0] == "powershell.exe"
        assert "[Environment]::GetFolderPath('MyDocuments')" in command[-1]
        encoded = base64.b64encode(str(document_folder).encode("utf-8")).decode("ascii")
        return SimpleNamespace(stdout=encoded)

    monkeypatch.setattr(projects, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(projects, "subprocess", SimpleNamespace(run=run))
    assert projects.prepare_project("Calibration", create=True) == (
        document_folder / "Soil MIR Studio" / "Projects" / "Calibration"
    )
    with pytest.raises(ValueError, match="valid folder name"):
        projects.prepare_project("NUL.xls", create=True)


def test_protects_raw_spectra_before_creating_or_probing_output(project_settings, tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    scan = raw / "sample.0"
    scan.write_bytes(b"original spectrum")
    link = tmp_path / "outside"
    link.symlink_to(raw, target_is_directory=True)
    with pytest.raises(ValueError, match="outside the original spectra"):
        projects.prepare_project(str(link), create=False, spectra_folders=(raw,))
    with pytest.raises(ValueError, match="outside the original spectra"):
        projects.check_output_directory(link / "new folder", raw, allow_missing=True)
    assert list(raw.iterdir()) == [scan]
    assert scan.read_bytes() == b"original spectrum"
