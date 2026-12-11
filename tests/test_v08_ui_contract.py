"""Preserve configurable inputs across pages and prevent new bulk-selection gaps."""
from collections import defaultdict
from io import BytesIO
import json
from pathlib import Path

import joblib
import numpy as np
import re

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from pe_sp_fixture import write_pe_sp
from soil_mir.methods import validation_method_label
from soil_mir.services.model_catalog import list_model_catalog
from soil_mir.services.profiles import save_profile
from soil_mir.ui_navigation import PAGES, section_key
from soil_mir.ui_state import SECTIONS
from test_csv_workflow import long_table
from test_prediction_helpers import _bundle
from test_quant2_archive_service import archive
from test_run_history import select_history_run
from test_v08_baseline_outputs import _qc_inputs, calibration_run  # noqa: F401
from v08_baseline_data import ROOT, paired_inputs
from v08_snapshot import FIXTURES, load, record
from v08_cleanup_contract import cleanup_contract

BULK_BUTTONS = {"Select all", "Unselect all"}
RESULT_SWITCHES = {
    section_key(page, label)
    for page in ("modeling_diagnostics", "modeling_detailed_results", "predict_results", "qc_export")
    for label in SECTIONS[page]
}
INPUTS = {
    "checkbox", "color_picker", "date_input", "file_uploader", "multiselect", "number_input",
    "radio", "select_slider", "selectbox", "slider", "text_area", "text_input", "time_input",
    "toggle",
}
FILES = {name: filename or "Home.py" for name, _, filename, _ in PAGES}
HASH = re.compile(r"(?<![a-f0-9])[a-f0-9]{64}(?![a-f0-9])|(?<![a-f0-9])[a-f0-9]{16}(?![a-f0-9])")
RUN_ID = re.compile(r"\b\d{8}_\d{6}(?:_\d{6})?(?=\b|_)|(?<=_)\d{8}_\d{6}(?:_\d{6})?(?=\b|_)")


def stable_key(key):
    if key is None:
        return None
    key = RUN_ID.sub("<run>", HASH.sub("<hash>", str(key)))
    for pattern, substitute in (
        (r"^(qc_mapping_upload_|qc_confirm_clear_)\d+$", r"\1<revision>"),
        (r"^qc_freeze_confirm_\d+_.+$", "qc_freeze_confirm_<selection>"),
        (r"^(predict_confirm_)\d+_", r"\1<revision>_"),
        (r"^(_rc6_value_qc_(?:file|plot)_)(?!filter$).+$", r"\1<sample>"),
        (r"^(qc_overrides_<hash>_)\d+$", r"\1<revision>"),
        (r"^(qc_table_\w+_)\d+_<hash>$", r"\1<revision>_<hash>"),
    ):
        key = re.sub(pattern, substitute, key)
    return key


def _editor_inputs(node):
    columns = json.loads(node.proto.columns or "{}")
    result = []
    for name, dtype in node.value.dtypes.items():
        entry = columns.get(str(name), {})
        if entry is None or entry.get("disabled"):
            continue
        label = entry.get("label") or str(name)
        kind = entry.get("type_config", {}).get("type")
        checkbox = kind == "checkbox" or pd.api.types.is_bool_dtype(dtype)
        result.append(("checkbox column" if checkbox else "editable column",
                       stable_key(node.key), label))
    return result


def _scopes(block, ancestors=()):
    if not hasattr(block, "children"):
        yield block, ancestors
        return
    for child in block.children.values():
        yield from _scopes(child, (*ancestors, block))


def _describe(identity):
    kind, key, label = identity
    return f"{kind} | {key or '(no key)'} | {label}"


def native_contract(app):
    """Return the observed parameters and lists missing either local bulk button."""
    inputs, lists, buttons = set(), [], []
    checkbox_groups = defaultdict(list)
    for node, ancestors in _scopes(app._tree):
        if node.type in INPUTS:
            identity = (node.type, stable_key(getattr(node, "key", None)), node.label)
            inputs.add(identity)
            if node.type == "multiselect":
                lists.append((identity, ancestors))
            elif node.type == "checkbox" and len(ancestors) > 1:
                # A keyed group, or adjacent unkeyed checkboxes in a local
                # container, can represent choices without using multiselect.
                local = ancestors[-1]
                scope = next((block for block in reversed(ancestors[1:]) if block.key), local)
                checkbox_groups[id(scope)].append((identity, ancestors, scope))
        elif node.type == "dataframe":
            selection_modes = {
                node.proto.SelectionMode.Name(mode) for mode in node.proto.selection_mode
            }
            offers_multiple = any(mode.startswith("MULTI_") for mode in selection_modes)
            if offers_multiple:
                identity = ("table selection", stable_key(node.key), "Table selection")
                inputs.add(identity)
                lists.append((identity, ancestors))
            elif selection_modes == {"SINGLE_ROW"} and (node.key or "").startswith("history_run_table_"):
                inputs.add(("table selection", stable_key(node.key), "Table selection"))
            if node.editing_mode != "read_only" and not node.proto.disabled:
                for identity in _editor_inputs(node):
                    inputs.add(identity)
                    if identity[0] == "checkbox column":
                        lists.append((identity, ancestors))
        elif node.type == "button" and node.label in BULK_BUTTONS:
            buttons.append((node, ancestors))
        elif node.type == "button" and node.key in RESULT_SWITCHES:
            inputs.add((node.type, node.key, node.label))

    for group in checkbox_groups.values():
        if len(group) < 2:
            continue
        _, scopes, scope = group[0]
        keys = [item[0][1] for item in group]
        # Independently named Boolean settings may share a panel. Treat
        # a keyed group, a local unkeyed group, or repeated option keys as a list.
        option_prefixes = {re.sub(r"_[^_]+$", "", key) for key in keys if key}
        prefix = next(iter(option_prefixes)) if len(option_prefixes) == 1 else ""
        shared_prefix = prefix and (
            not prefix.startswith("_rc6_value_") or "_" in prefix.removeprefix("_rc6_value_")
        )
        regional_options = all((key or "").startswith("_rc6_value_qc_reg_on_") for key in keys)
        local_unkeyed = scope.type not in {"main", "sidebar"} and not any(keys)
        if not (scope.key or local_unkeyed or shared_prefix or regional_options):
            continue
        scope_end = next(index + 1 for index, block in enumerate(scopes) if block is scope)
        identity = ("checkbox list", stable_key(scope.key),
                    " | ".join(sorted(item[0][2] for item in group)))
        lists.append((identity, scopes[:scope_end]))
    violations = set()
    for identity, ancestors in lists:
        found = set()
        if identity[:2] == ("checkbox column", "modeling_property_table_<hash>"):
            # This shared table has two independent selection columns. Each
            # column is paired with an explicitly keyed selection control.
            header = f"modeling_{identity[2].lower()}_header"
            found = {button.label for button, parents in buttons
                     if any(block.key == header for block in parents[1:])}
        for scope in reversed(ancestors[1:]):
            # Only one list may borrow an unqualified pair from this scope.
            if sum(any(block is scope for block in parents) for _, parents in lists) == 1:
                found |= {button.label for button, parents in buttons
                          if any(block is scope for block in parents)}
            if found == BULK_BUTTONS:
                break
        for label in BULK_BUTTONS - found:
            violations.add(f"{_describe(identity)} | missing {label}")
    return inputs, violations


class Contract:
    def __init__(self):
        self.sections = defaultdict(set)
        self.violations = set()

    def collect(self, page, app):
        assert not app.exception, (page, [item.value for item in app.exception])
        assert not app.error, (page, [item.value for item in app.error])
        section = app.session_state["rc6_section_" + page] if page in SECTIONS else "Main"
        if page == "modeling" and section == "Results":
            page = "modeling_results"
            section = app.session_state["rc6_section_modeling_results"]
        inputs, violations = native_contract(app)
        self.sections[f"{page}/{section}"].update(inputs)
        self.violations.update(violations)

    def open(self, page, state=None):
        app = AppTest.from_file(ROOT / "app" / FILES[page], default_timeout=60)
        for key, value in (state or {}).items():
            app.session_state[key] = value
        self.collect(page, app.run())
        return app

    def section(self, page, app, name):
        app.button(key=section_key(page, name)).click().run()
        self.collect(page, app)

    def set(self, page, app, kind, key, value):
        getattr(app, kind)(key=key).set_value(value).run()
        self.collect(page, app)

    def click(self, page, app, label):
        button, = [button for button in app.button if button.label == label]
        assert not button.disabled
        button.click().run()
        self.collect(page, app)


def _qc(contract, tmp_path, monkeypatch):
    page = "qc"
    source = tmp_path / "qc-spectra"
    _qc_inputs(source, monkeypatch)
    axis = np.linspace(4000, 450, 121)
    write_pe_sp(source / "unmatched.sp", np.sin(axis / 150), axis[0], axis[-1])
    labs = tmp_path / "qc-laboratories"
    labs.mkdir()
    long_table(labs)
    linked = contract.open(page, {"rc7_data_applied_spectra_dir": str(labs)})
    linked.button(key="rc7_qc_linked").click().run()
    contract.collect(page, linked)
    mapping = BytesIO()
    pd.DataFrame({"File Name": ["NSDA-1_1_A1.0"], "Sample": ["NSDA-1"],
                  "Replicate": [1]}).to_excel(mapping, index=False)
    app = contract.open(page, {"rc6_qc_mapping": ("mapping.xlsx", mapping.getvalue())})
    contract.click(page, app, "Remove identity mapping")
    contract.set(page, app, "selectbox", "_rc6_value_qc_pattern", "Custom")
    contract.set(page, app, "radio", "_rc6_value_qc_custom_syntax", "Advanced regular expression")
    contract.set(page, app, "selectbox", "_rc6_value_qc_pattern", "Auto")
    contract.set(page, app, "radio", "_rc6_value_qc_range_mode", "manual")
    contract.set(page, app, "radio", "_rc6_value_qc_range_mode", "auto")
    contract.set(page, app, "radio", "_rc6_value_qc_mode", "Advanced")
    for check in list(app.checkbox):
        if check.key and check.key.startswith("_rc6_value_qc_reg_on_") and not check.value:
            contract.set(page, app, "checkbox", check.key, True)
    contract.set(page, app, "radio", "_rc6_value_qc_mode", "USDA-inspired")
    contract.set(page, app, "text_input", "_rc6_value_qc_dir", str(source))
    contract.click(page, app, "Run QC")
    assert app.session_state["rc6_section_qc"] == "Samples"
    contract.set(page, app, "selectbox", "_rc6_value_qc_preview_method", "SG Smoothing")
    contract.set(page, app, "selectbox", "_rc6_value_qc_preview_range", "Custom")
    for name in SECTIONS[page][2:]:
        contract.section(page, app, name)
        if name == "Compare":
            app.button(key=section_key("qc_compare", "Cross-setting")).click().run()
            for key in ("_rc6_value_qc_cross_method", "_rc6_value_qc_cross_stats_method"):
                contract.set(page, app, "selectbox", key, "SG Smoothing")
            contract.set(page, app, "selectbox", "_rc6_value_qc_cross_range", "Custom")
            app.button(key=section_key("qc_cross", "Preprocessing methods")).click().run()
            contract.click(page, app, "Compare all preprocessing methods")
            app.button(key=section_key("qc_method_values", "Per-sample values")).click().run()
            contract.collect(page, app)
        if name == "Export":
            for choice in ("Review decisions", "Rescan list", "USDA scan scores"):
                contract.set(page, app, "radio", "_rc6_value_qc_export_view", choice)
            app.button(key=section_key("qc_export", "Spectral files")).click().run()
            contract.set(page, app, "radio", "_rc6_value_qc_export_format", "CSV table")
            app.button(key=section_key("qc_export", "Review snapshots")).click().run()
            contract.click(page, app, "Save review snapshot")
            snapshot = Path(app.session_state["qc_saved_folder"]) / "QC_Manifest.json"
            uploader, = [item for item in app.file_uploader if "manifest" in item.label]
            uploader.set_value((snapshot.name, snapshot.read_bytes(), "application/json")).run()
            contract.collect(page, app)
        if name == "Calibration":
            contract.set(page, app, "radio", "_rc6_value_qc_calibration_setting", "Bruker")


def _modeling(contract, tmp_path, results):
    spectra, reference = paired_inputs(tmp_path / "inputs")
    output = tmp_path / "output"
    output.mkdir()
    save_profile(output, "baseline", {"soil_mir_selected_properties": ["STC"]})
    app = contract.open("modeling")
    for field, path in (("spectra", spectra), ("reference", reference), ("output", output)):
        contract.set("modeling", app, "text_input", f"_rc6_value_soil_mir_{field}_input", str(path))
    contract.click("modeling", app, "Check data")
    contract.set("modeling", app, "multiselect", "_rc6_value_data_properties", ["STC", "STN"])
    contract.set("modeling", app, "multiselect", "_rc6_cfg_cfg_selected_properties", ["STC", "STN"])
    contract.section("modeling", app, "Data")
    contract.section("modeling", app, "Validation")
    contract.set("modeling", app, "multiselect", "_rc6_cfg_cfg_validation_methods",
                 ["kfold", "monte_carlo", "kennard_stone"])
    contract.set("modeling", app, "selectbox", "_rc6_cfg_cfg_ks_representation", "derivative_snv")
    contract.section("modeling", app, "Train")

    contract.open("modeling", {
        "rc6_requested_section_modeling": "Train",
        "soil_mir_properties": ["STC"], "soil_mir_sg_polyorder": 3,
    })

    workbook = Path(results["STC::kfold"]["artifacts"]["workbook"])
    run_dir = workbook.parents[2]
    app = contract.open("modeling", {
        "rc6_requested_section_modeling": "Results",
        "soil_mir_results": results, "soil_mir_last_run_dir": str(run_dir),
    })
    contract.click("modeling", app, "Fit and save final model")
    for name in SECTIONS["modeling_results"][1:]:
        app.button(key=section_key("modeling_results", name)).click().run()
        contract.collect("modeling", app)
    return run_dir.parent, spectra, reference


def _predict_and_history(contract, tmp_path, library, spectra, reference, monkeypatch):
    page = "predict"
    app = contract.open(page)
    contract.set(page, app, "text_input", "_rc6_predict_path_rc6_predict_root_input", str(library))
    entry = next(item for item in list_model_catalog(library) if item["property"] == "STC")
    widget, = [widget for widget in app.selectbox if widget.label == "Saved model"]
    contract.set(page, app, "selectbox", widget.key, entry["id"])
    assert app.selectbox(key=widget.key).value == entry["id"]
    label, = [option for option in widget.options if option.startswith(entry["run_label"] + " · ")
              and f" · {entry['property']} · " in option and option.endswith(entry["variant"])]
    fields = label.split(" · ")
    assert fields[:3] == [entry["run_label"], entry["property"], validation_method_label("kfold")]
    assert fields[3:6] == [entry["final_model"]["preprocessing"],
                           f"rank {entry['final_model']['rank']}",
                           f"R² {entry['source_metrics']['R2']:.4g}"]
    contract.set(page, app, "radio", "_rc6_value_predict_source", "Browse model file")

    legacy = tmp_path / "legacy.joblib"
    joblib.dump(_bundle(np.linspace(600, 4001, 64)), legacy)
    contract.set(page, app, "text_input", "_rc6_predict_path_rc6_predict_manual_path", str(legacy))
    contract.click(page, app, "Preview selected model")
    contract.click(page, app, "Use selected model file")
    contract.set(page, app, "text_input", "_rc6_predict_path_soil_mir_predict_spectra_input",
                 str(spectra))
    contract.set(page, app, "text_input", "_rc6_predict_path_soil_mir_predict_reference_input",
                 str(reference))
    contract.set(page, app, "selectbox", "_rc6_value_predict_reference_sheet", "STC")
    contract.set(page, app, "checkbox", "_rc6_value_predict_crop", True)
    contract.set(page, app, "radio", "_rc6_value_predict_extrapolation_mode", "Manual")
    contract.set(page, app, "radio", "_rc6_value_predict_extrapolation_mode", "Automatic")
    contract.click(page, app, "Check only")
    # The control inventory also covers the result-only navigation.
    app.session_state["soil_mir_prediction_result"] = {
        "bundle": {}, "mode": "External validation",
        "sample_predictions": pd.DataFrame({"Measured": [1.0], "Predicted": [1.1]}),
        "file_predictions": pd.DataFrame(),
    }
    contract.section(page, app, "Results")
    # The four historical choices now identify the same artifact in one list.
    selections = contract.sections["predict/Model"]
    selections.remove(("selectbox", stable_key(widget.key), "Saved model"))
    selections.update(("model choice", stable_key(widget.key), field) for field in (
        "Calibration run", "Soil property", "Validation method", "Model variant",
    ))

    app = contract.open("history")
    saved, _ = archive(tmp_path)
    monkeypatch.setattr("soil_mir.ui_archive.load_quant2", lambda path: saved)
    monkeypatch.setattr("soil_mir.services.quant2_archive.load_quant2", lambda path: saved)
    contract.set("history", app, "text_input", "_rc6_value_archive_method_path", str(saved.path))
    contract.click("history", app, "Build from archive")
    archive_action, = [item for item in app.radio if item.label == "Calibration operation"]
    archive_action.set_value("Run optimization").run()
    contract.click("history", app, "Select all")
    prep = app.multiselect(key="_rc6_value_archive_preprocessing")
    assert len(prep.value) == len(prep.options)
    contract.click("history", app, "Unselect all")
    assert app.multiselect(key=prep.key).value == []
    app.text_input(key="_rc6_value_archive_method_path").set_value("").run()
    contract.set("history", app, "text_input", "_rc6_value_history_root", str(library))
    select_history_run(app, entry["run_id"])
    contract.collect("history", app)
    for name in SECTIONS["history"][1:]:
        contract.section("history", app, name)
        if name == "Saved Models":
            for label, value in (("Soil property", "STC"), ("Validation method", "kfold"),
                                 ("Model variant", entry["id"])):
                widget, = [widget for widget in app.selectbox if widget.label == label]
                contract.set("history", app, "selectbox", widget.key, value)


@pytest.fixture(scope="module")
def observed_contract(tmp_path_factory, request):
    tmp_path = tmp_path_factory.mktemp("v08-ui")
    _, results = request.getfixturevalue("calibration_run")
    with pytest.MonkeyPatch.context() as monkeypatch:
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("USERPROFILE", str(home))
        contract = Contract()
        for page in FILES:
            contract.open(page)
        _qc(contract, tmp_path, monkeypatch)
        library, spectra, reference = _modeling(contract, tmp_path, results)
        _predict_and_history(contract, tmp_path, library, spectra, reference, monkeypatch)
        component_sections, component_violations = cleanup_contract()
        contract.sections.update(component_sections)
        contract.violations.update(component_violations)
    return contract


def test_ui_parameters_survive_relayout(request, observed_contract):
    actual = {section: sorted(_describe(item) for item in items)
              for section, items in sorted(observed_contract.sections.items())}
    if request.config.getoption("--update-baseline"):
        record("ui_parameters.json", actual, indent=2)
        return
    expected = load("ui_parameters.json")
    available = {item for items in actual.values() for item in items}
    assert len({item for items in expected.values() for item in items}) == 216 + len(RESULT_SWITCHES)
    missing = {}
    for section, items in expected.items():
        observed = (set(actual.get(section, ())) if section.startswith(
            ("qc/", "modeling/", "modeling_results/", "predict/", "history/")) else available)
        if absent := set(items) - observed:
            missing[section] = sorted(absent)
    assert not missing, f"Missing configurable inputs from the v0.7.4 baseline: {missing}"
    configuration_widgets = {"multiselect | _rc6_cfg_cfg_selected_properties | Properties",
                             "text_input | (no key) | Profile name",
                             "selectbox | configuration_profile_selector | Profile"}
    def config_inputs(sections):
        return {
            item for name in ("modeling/Train", "modeling/Validation", "modeling/Properties")
            for item in sections[name]
            if " | _rc6_cfg_" in item or item in configuration_widgets
        }

    assert config_inputs(actual) == config_inputs(expected)


def test_multiselect_lists_have_bulk_buttons(request, observed_contract):
    name = "ui_bulk_exceptions.json"
    if request.config.getoption("--update-baseline"):
        # Initial capture is explicit. Later refreshes may only remove exceptions.
        if (FIXTURES / name).exists():
            assert observed_contract.violations <= set(load(name)), "New bulk-selection violations"
        record(name, sorted(observed_contract.violations), indent=2)
        return
    allowed = set(load(name))
    unexpected = observed_contract.violations - allowed
    assert not unexpected, "New bulk-selection violations:\n" + "\n".join(sorted(unexpected))
    resolved = allowed - observed_contract.violations
    assert not resolved, (
        "Remove resolved exceptions with --update-baseline -k multiselect_lists:\n"
        + "\n".join(sorted(resolved))
    )


def test_bulk_buttons_only_cover_their_own_choice_list():
    app = AppTest.from_string("""
import streamlit as st

with st.container(key="covered"):
    st.multiselect("Properties", ["STC", "STN"], key="properties")
    st.button("Select all")
    st.button("Unselect all")

with st.container(key="uncovered"):
    st.multiselect("Methods", ["A", "B"], key="methods")

st.checkbox("Raw spectra", key="candidate_raw")
st.checkbox("SNV", key="candidate_snv")
""").run()
    assert not app.exception
    _, violations = native_contract(app)
    assert violations == {
        f"{item} | missing {label}"
        for item in ("multiselect | methods | Methods",
                     "checkbox list | (no key) | Raw spectra | SNV")
        for label in BULK_BUTTONS
    }
