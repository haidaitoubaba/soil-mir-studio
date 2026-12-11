from contextlib import ExitStack
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from soil_mir import ui_state
from soil_mir.services import spectral_qc
from soil_mir.ui_navigation import section_key
from test_qc_sections import PAGE, button, export_section, section
from test_v08_baseline_outputs import _qc_inputs
from v08_baseline_data import write_csv_scan


@pytest.fixture
def workbench(tmp_path, monkeypatch):
    # Keep the app's spectra cache outside the research folders.
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    spectra = tmp_path / "scans"
    spectra.mkdir()
    axis = np.linspace(500, 4100, 341)
    for sample in ("S1", "S2"):
        for rep in (1, 2, 3):
            write_csv_scan(spectra / f"{sample}_{rep}.csv", axis, 1 + np.sin(axis / 100))
    app = AppTest.from_file(PAGE, default_timeout=60).run()
    app.text_input(key="_rc6_value_qc_dir").set_value(str(spectra)).run()
    assert not app.exception and not app.error
    return app


def run_qc(app):
    button(app, "Run QC").click().run()
    assert not app.exception and not app.error
    assert app.session_state["rc6_section_qc"] == "Samples"


def save_decision(app, decision, reason):
    next(radio for radio in app.radio if radio.label == "Decision").set_value(decision)
    next(field for field in app.text_area if field.label == "Reason (optional)").set_value(reason)
    button(app, "Save review decision").click().run()
    assert not app.exception and not app.error


@pytest.mark.parametrize("entry", ["direct", "first_route", "sidebar"])
def test_new_session_opens_qc_setup(entry):
    if entry == "direct":
        app = AppTest.from_file(PAGE)
    else:
        app = AppTest.from_file(PAGE.parents[1] / "Home.py")
        if entry == "sidebar":
            app.run()
        app.switch_page("pages/1_Spectral_QC.py")
    app.run()

    assert not app.exception and not app.error
    assert app.session_state["rc6_section_qc"] == "Setup"
    assert app.text_input(key="_rc6_value_qc_dir").value == ""
    assert app.text_input(key="_rc6_value_qc_output").value == ""
    assert any("Choose a spectra folder or CSV/.dpt file to preview sample grouping" in item.value
               for item in app.info)


def test_review_and_calibration_counts_distinguish_suggested_and_saved(workbench):
    app = workbench
    assert any(
        c.value == "Selected folder · scans · 2 samples · 1 instrument setting · 6 scans"
        for c in app.caption
    )
    run_qc(app)
    batch, = [block for block in app.expander if block.label == "Batch review decisions"]
    assert not batch.proto.expanded
    assert {metric.label: metric.value for metric in batch.metric} == {
        "Scans pending review": "6", "Saved: Keep": "0", "Saved: Exclude": "0",
        "Saved: Rescan required": "0",
    }

    section(app, "Export")
    preview, = [
        node for node in app.dataframe
        if "Manual decision" in node.value and node.value["Manual decision"].eq("Not saved").any()
    ]
    columns = json.loads(preview.proto.columns)
    assert columns["Recommended decision"]["label"] == "Suggested"
    assert columns["Manual decision"]["label"] == "Saved decision"
    assert preview.value["Recommended decision"].eq("Keep").all()
    assert preview.value["Manual decision"].eq("Not saved").all()
    editor, = [node for node in app.dataframe if (node.key or "").startswith("qc_table_agreed_")]
    assert editor.value["Manual decision"].eq("Pending review").all()
    assert not app.session_state["qc_reviews"]

    section(app, "Calibration")
    details, = [block for block in app.expander if block.label == "Calibration details"]
    assert "Scans to retain: 6 · Scans to exclude: 0" in {
        line.value for line in details.markdown
    }
    assert any(line.value == "Ready to freeze · 0 unresolved scans." for line in app.success)
    assert not app.session_state["qc_reviews"]


def test_export_switch_renders_one_view_and_remembers_report_choice(workbench):
    app = workbench
    run_qc(app)
    section(app, "Export")
    assert app.session_state["rc6_section_qc_export"] == "Reports"
    assert app.radio(key="_rc6_value_qc_export_view").options == [
        "Agreed spectra", "Review decisions", "Rescan list", "USDA-style scan scores",
        "Comparison tables",
    ]
    assert button(app, "Save Excel QC report")
    assert not app.file_uploader
    assert not any(item.label == "Export selected spectra" for item in app.button)

    app.radio(key="_rc6_value_qc_export_view").set_value("USDA scan scores").run()
    export_section(app, "Review snapshots")
    assert button(app, "Save review snapshot") and len(app.file_uploader) == 1
    assert not app.dataframe
    assert not any(item.label in {"Save Excel QC report", "Export selected spectra"}
                   for item in app.button)

    export_section(app, "Spectral files")
    assert button(app, "Export selected spectra")
    assert not app.file_uploader and not app.dataframe
    assert not any(item.label in {"Save Excel QC report", "Save review snapshot"}
                   for item in app.button)
    section(app, "Samples")
    section(app, "Export")
    assert button(app, "Export selected spectra")
    export_section(app, "Reports")
    assert app.radio(key="_rc6_value_qc_export_view").value == "USDA scan scores"


def test_setup_readiness_and_run_precede_grouping_previews(workbench):
    app = workbench
    source = Path(app.text_input(key="_rc6_value_qc_dir").value)
    (source / "S1_3.csv").unlink()
    (source / "S2_3.csv").rename(source / "unmatched.csv")
    app.run()  # Accept the new inventory before setting a target for it.
    app.number_input(key="_rc6_value_qc_expected").set_value(3).run()
    assert not app.exception and not app.error
    nodes = list(app._tree)
    readiness, = [item for item in app.warning if "groups found" in item.value]
    assert readiness.value == "2 groups found · 2 groups needing a check · 1 unmatched file"
    run = button(app, "Run QC")
    assert nodes.index(readiness) < nodes.index(run)
    previews = {item.label: item for item in app.expander}
    for name in ("Grouping preview", "Scan identities and matched rules", "Unmatched files",
                 "Groups that need a check"):
        assert nodes.index(run) < nodes.index(previews[name])
        assert not previews[name].proto.expanded


def test_failed_pair_explains_why_no_single_scan_is_suspect(workbench):
    app = workbench
    source = Path(app.text_input(key="_rc6_value_qc_dir").value)
    (source / "S1_3.csv").unlink()
    axis = np.linspace(500, 4100, 341)
    write_csv_scan(source / "S1_2.csv", axis, 1 + np.cos(axis / 100))
    app.selectbox(key="_rc6_value_qc_count_mode").set_value("Planned count unknown").run()
    run_qc(app)
    assert any("failed comparison: S1_2.csv" in item.value for item in app.markdown)
    assert any("without identifying which scan caused it" in item.value for item in app.caption)


def test_review_actions_preserve_scope_reasons_and_revision(workbench):
    app = workbench
    run_qc(app)
    state = app.session_state
    revision = state["qc_review_revision"]
    assert [app.button(key=f"qc_count_{status}").label
            for status in ("Pass", "Review", "Fail", "Incomplete")] == [
        ":green[Pass · 2]", ":orange[Review · 0]", ":red[Fail · 0]", ":gray[Incomplete · 0]",
    ]
    assert any(c.value == "Scope: physical sample" for c in app.caption)
    assert any(c.value.startswith("Scope: scan.") for c in app.caption)

    for decision in ("Keep", "Exclude", "Rescan required"):
        save_decision(app, decision, f"Reason for {decision}")
        assert state["qc_reviews"]["S1_1.csv"]["decision"] == decision
        assert state["qc_reviews"]["S1_1.csv"]["reason"] == f"Reason for {decision}"
    assert state["qc_review_revision"] == revision + 3

    state["qc_frozen"] = "/tmp/previous-frozen-manifest.json"
    button(app, "Undo last review change").click().run()
    assert state["qc_reviews"]["S1_1.csv"]["decision"] == "Exclude"
    assert state["qc_reviews"]["S1_1.csv"]["reason"] == "Reason for Exclude"
    assert state["qc_review_revision"] == revision + 4
    assert "qc_frozen" not in state

    button(app, "Apply recommendations for this group").click().run()
    assert set(state["qc_reviews"]) == {"S1_1.csv", "S1_2.csv", "S1_3.csv"}
    assert state["qc_reviews"]["S1_1.csv"]["decision"] == "Exclude"
    assert state["qc_reviews"]["S1_2.csv"]["source"] == "Applied recommendation"
    assert state["qc_review_revision"] == revision + 5

    review_status = "_rc6_value_qc_queue_review"
    app.selectbox(key=review_status).set_value("Pending review").run()
    assert app.selectbox(key="_rc6_value_qc_sample").options == ["S2"]
    app.selectbox(key=review_status).set_value("Reviewed").run()
    assert app.selectbox(key="_rc6_value_qc_sample").options == ["S1"]
    app.selectbox(key=review_status).set_value("All samples").run()

    button(app, "Apply recommended decisions to unreviewed files").click().run()
    assert len(state["qc_reviews"]) == 6
    before_clear = state["qc_reviews"].copy()
    assert button(app, "Clear all decisions").disabled
    confirm = next(check for check in app.checkbox if check.label.startswith("Confirm clearing"))
    confirm.check().run()
    assert not button(app, "Clear all decisions").disabled
    assert state["qc_reviews"] == before_clear
    button(app, "Clear all decisions").click().run()
    assert not state["qc_reviews"] and button(app, "Clear all decisions").disabled
    assert state["qc_review_revision"] == revision + 7
    button(app, "Undo last decision change").click().run()
    assert state["qc_reviews"] == before_clear
    assert state["qc_review_revision"] == revision + 8
    assert not app.exception and not app.error


def test_samples_without_qc_can_go_to_setup(workbench):
    fresh = AppTest.from_file(PAGE).run()
    for app in (fresh, workbench):
        section(app, "Samples")
        assert any("run qc" in message.value.lower() for message in app.info)
        button(app, "Go to Setup").click().run()
        assert app.session_state["rc6_section_qc"] == "Setup"
        assert not app.exception


def test_count_shortcuts_share_sample_status_filters_and_clear_defaults(workbench):
    app = workbench
    run_qc(app)
    statuses = "_rc6_value_qc_status_filter"
    plan = "_rc6_value_qc_plan_filter"
    review = "_rc6_value_qc_queue_review"
    sample = "_rc6_value_qc_sample"
    assert app.multiselect(key=statuses).value == ["Pass", "Review", "Fail", "Incomplete"]

    app.button(key="qc_count_Pass").click().run()
    assert app.multiselect(key=statuses).value == ["Pass"]
    assert app.selectbox(key=sample).options == ["S1", "S2"]
    app.multiselect(key=statuses).set_value(["Fail"]).run()
    assert app.button(key="qc_count_Fail").proto.icon == ":material/check:"
    assert not any(widget.key == sample for widget in app.selectbox)
    assert any("No sample groups match these filters" in item.value for item in app.info)

    app.multiselect(key=plan).set_value(app.multiselect(key=plan).options).run()
    app.selectbox(key=review).set_value("Reviewed").run()
    app.button(key="qc_count_Review").click().run()
    assert app.multiselect(key=statuses).value == ["Review"]
    assert app.multiselect(key=plan).value and app.selectbox(key=review).value == "Reviewed"

    app.button(key="qc_status_filter_unselect_all").click().run()
    assert app.multiselect(key=statuses).value == []
    assert any("No sample QC statuses are selected" in item.value for item in app.info)
    app.button(key="qc_status_filter_select_all").click().run()
    assert app.multiselect(key=statuses).value == app.multiselect(key=statuses).options
    assert not any(widget.key == sample for widget in app.selectbox)
    button(app, "Clear filters").click().run()
    assert app.multiselect(key=statuses).value == app.multiselect(key=statuses).options
    assert app.multiselect(key=plan).value == []
    assert app.selectbox(key=review).value == "All samples"
    assert app.selectbox(key=sample).options == ["S1", "S2"]
    assert not app.exception and not app.error


def test_samples_places_scan_decision_below_queue_and_batch_editor_below_columns(workbench):
    app = workbench
    run_qc(app)
    columns = app.get("column")
    queue, = [col for col in columns if "Sample queue" in [item.value for item in col.subheader]]
    evidence, = [col for col in columns if "S1 · 3 scans" in [item.value for item in col.subheader]]
    queue_table, = queue.dataframe
    form, = queue.get("form")
    assert queue.selectbox(key="_rc6_value_qc_file_S1").label == "Exact file / scan ID"
    assert [radio.label for radio in form.radio] == ["Decision"]
    assert [field.label for field in form.text_area] == ["Reason (optional)"]
    assert [item.label for item in form.button] == ["Save review decision"]
    assert list(queue).index(queue_table) < list(queue).index(form)
    assert "#28654C" in queue_table.proto.arrow_data.styler.styles
    assert scan_table(app) in evidence.dataframe and evidence.get("plotly_chart")
    editor, = [node for node in app.data_editor if node.key.startswith("qc_table_sample_")]
    assert all(editor not in column.dataframe for column in columns)
    main = list(app.main)
    assert main.index(queue) < main.index(evidence) < main.index(editor)


def scan_table(app):
    table, = [node for node in app.dataframe if (node.key or "").startswith("qc_scan_picker_")]
    return table


def select_scan_from_sorted_table(app, visible_row):
    table = scan_table(app)
    assert table.editing_mode == "read_only"
    assert list(table.proto.selection_mode) == [table.proto.SelectionMode.SINGLE_ROW]
    assert json.loads(table.proto.columns)["File Name"]["pinned"]
    # A descending browser sort reports an original frame position, not a screen row.
    filenames = table.value["File Name"].reset_index(drop=True)
    row = int(filenames.sort_values(ascending=False).index[visible_row])
    assert row != visible_row
    widgets = app._tree.get_widget_states()
    event = widgets.widgets.add(id=table.proto.id)
    event.string_value = json.dumps({"selection": {"rows": [row], "columns": [], "cells": []}})
    app._run(widgets)
    assert not app.exception and not app.error
    return filenames.iloc[row]


def test_scan_selection_links_sorted_rows_to_plot_and_exact_review_file(workbench):
    app = workbench
    run_qc(app)
    assert any(title.value == "S1 · 3 scans" for title in app.subheader)
    first_table = scan_table(app).key
    app.multiselect(key="_rc6_value_qc_plot_S1").set_value(["S1_1.csv"]).run()
    file = select_scan_from_sorted_table(app, 0)
    assert file == "S1_3.csv"
    assert app.selectbox(key="_rc6_value_qc_file_S1").value == file
    traces = json.loads(app.get("plotly_chart")[0].proto.spec)["data"]
    assert any(trace["meta"] == file and trace["name"].endswith("(selected)")
               and trace["line"]["width"] == 3 for trace in traces)
    assert any(trace["meta"] == "S1_1.csv" and trace["name"].endswith("(reference)")
               and trace["line"]["dash"] == "dash" for trace in traces)
    assert not app.session_state["qc_reviews"]
    save_decision(app, "Exclude", "Sorted scan")
    assert set(app.session_state["qc_reviews"]) == {file}
    form, = [node for node in app.get("form") if any(
        widget.label == "Save review decision" for widget in node.button
    )]
    assert [notice.value for notice in form.success] == [f"Saved Exclude for {file}."]

    button(app, "Apply recommendations for this group").click().run()
    previous = app.session_state["qc_reviews"].copy()
    # A submission from the old form cannot be applied as the queue changes groups.
    app.selectbox(key="_rc6_value_qc_queue_review").set_value("Pending review")
    save_decision(app, "Rescan required", "Stale form")
    assert app.selectbox(key="_rc6_value_qc_sample").value == "S2"
    assert app.session_state["qc_reviews"] == previous
    assert scan_table(app).key != first_table
    assert app.selectbox(key="_rc6_value_qc_file_S2").value == "S2_1.csv"
    second = select_scan_from_sorted_table(app, 0)
    assert second == "S2_3.csv"
    save_decision(app, "Rescan required", "Filtered group")
    reviews = app.session_state["qc_reviews"]
    assert {name: reviews[name] for name in previous} == previous
    assert set(reviews) - set(previous) == {second}
    assert reviews[second]["reason"] == "Filtered group"

    app.selectbox(key="_rc6_value_qc_queue_review").set_value("All samples").run()
    app.selectbox(key="_rc6_value_qc_sample").set_value("S1").run()
    assert app.selectbox(key="_rc6_value_qc_file_S1").value == file
    save_decision(app, "Keep", "Returned group")
    assert app.session_state["qc_reviews"][file]["reason"] == "Returned group"
    assert app.session_state["qc_reviews"][second]["reason"] == "Filtered group"


def test_browsing_settings_does_not_review_scans(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    directory = tmp_path / "mixed"
    _qc_inputs(directory, monkeypatch)
    app = AppTest.from_file(PAGE, default_timeout=60).run()
    app.text_input(key="_rc6_value_qc_dir").set_value(str(directory)).run()
    run_qc(app)
    initial = app.session_state["qc_review_revision"]
    sample = app.selectbox(key="_rc6_value_qc_sample")
    same_physical = [item for item in sample.options if item.startswith("NSDA-1 [")]
    assert len(same_physical) >= 2
    for option in same_physical:
        app.selectbox(key=sample.key).set_value(option).run()
        assert any(c.value == "Physical sample: NSDA-1" for c in app.caption)
        assert any(c.value == "Scope: sample × setting · " + option.split("[", 1)[1][:-1]
                   for c in app.caption)
        assert not app.exception and not app.error
    section(app, "Compare")
    app.button(key=section_key("qc_compare", "Cross-setting")).click().run()
    assert any(c.value.startswith("Scope: physical sample.") for c in app.caption)
    before = app.session_state["qc_reviews"]
    app.button(key="qc_cross_shown_unselect_all").click().run()
    assert app.multiselect(key="_rc6_value_qc_cross_shown").value == []
    app.button(key="qc_cross_shown_select_all").click().run()
    overlay = app.multiselect(key="_rc6_value_qc_cross_shown")
    assert overlay.value == overlay.options
    app.selectbox(key="_rc6_value_qc_cross_b").set_value("Bruker").run()
    assert not before and app.session_state["qc_reviews"] == before
    assert app.session_state["qc_review_revision"] == initial


def test_setup_counts_advanced_changes_and_resets_acceptance_in_callback(workbench):
    app = workbench

    def expected_title(label):
        grouping, = [block for block in app.expander if block.label.startswith("File grouping")]
        scoring, = [block for block in app.expander if block.label.startswith("Scoring rules")]
        assert grouping.label == "File grouping" and not grouping.proto.expanded
        assert grouping.selectbox(key="_rc6_value_qc_pattern").value == "Auto"
        assert scoring.label == label and not scoring.proto.expanded
        assert button(scoring, "Reset acceptance defaults")

    expected_title("Scoring rules")
    app.number_input(key="_rc6_value_qc_similarity").set_value(99.75).run()
    expected_title("Scoring rules (1 changed)")
    app.checkbox(key="_rc6_value_qc_exclude_co2").check().run()
    app.radio(key="_rc6_value_qc_mode").set_value("Advanced").run()
    app.button(key="qc_regions_select_all").click().run()
    enabled = [check for check in app.checkbox if "_rc6_value_qc_reg_on_" in (check.key or "")]
    assert len(enabled) == 7 and all(check.value for check in enabled)
    expected_title("Scoring rules (10 changed)")
    app.button(key="qc_regions_unselect_all").click().run()
    expected_title("Scoring rules (3 changed)")
    region = next(check for check in app.checkbox if check.key == enabled[0].key)
    region.check().run()
    pass_limit = next(field for field in app.number_input if field.label == "Pass limit (AU)")
    pass_limit.set_value(.02).run()
    expected_title("Scoring rules (5 changed)")

    button(app, "Reset acceptance defaults").click().run()
    assert not app.exception and not app.error
    assert app.radio(key="_rc6_value_qc_mode").value == "USDA-inspired"
    assert app.number_input(key="_rc6_value_qc_similarity").value == 99.6
    assert app.checkbox(key="_rc6_value_qc_exclude_co2").value
    expected_title("Scoring rules (1 changed)")


def test_switch_sample_runs_only_fragment_without_batch_diagnostics_or_reports(workbench):
    app = workbench
    names = (
        "evaluate_review", "prepare_cross_setting", "batch_comparison_tables",
        "cross_setting_tables", "cross_method_samples", "cross_method_comparison", "report_bytes",
    )
    with ExitStack() as stack:
        spies = {name: stack.enter_context(
            patch.object(spectral_qc, name, wraps=getattr(spectral_qc, name)),
        ) for name in names}
        navigation = stack.enter_context(
            patch.object(ui_state, "section_navigation", wraps=ui_state.section_navigation),
        )
        # Run once after patching so the page imports the spies into the stored fragment.
        app.run()
        run_qc(app)
        for name in names[1:]:
            assert spies[name].call_count == 0
        for spy in spies.values():
            spy.reset_mock()
        navigation.reset_mock()

        sample = app.selectbox(key="_rc6_value_qc_sample")
        assert len(sample.options) == 2
        next_sample = sample.options[1]
        button(app, "Next sample").click().run()
        assert app.selectbox(key=sample.key).value == next_sample
        app.selectbox(key=sample.key).set_value(sample.options[0]).run()
        assert app.selectbox(key=sample.key).value == sample.options[0]
        assert app.get("plotly_chart") and not app.exception and not app.error
        assert navigation.call_count == 0
        assert {name: spy.call_count for name, spy in spies.items()} == dict.fromkeys(names, 0)

        section(app, "Compare")
        assert spies["prepare_cross_setting"].call_count == 1
        assert spies["batch_comparison_tables"].call_count == 1
        assert spies["report_bytes"].call_count == 0
        section(app, "Samples")
        app.selectbox(key=sample.key).set_value(next_sample).run()
        assert spies["batch_comparison_tables"].call_count == 1
        assert spies["report_bytes"].call_count == 0


def test_sample_switch_invalidates_results_when_input_files_change(workbench):
    app = workbench
    run_qc(app)
    state = app.session_state
    state["qc_frozen"] = "/tmp/previous-frozen-manifest.json"
    path = Path(state["rc6_value_qc_dir"]) / "S1_1.csv"
    with path.open("a", encoding="utf-8") as stream:
        stream.write("\n")
    button(app, "Next sample").click().run()
    assert not app.exception
    assert any("Input files have changed" in item.value for item in app.warning)
    assert not app.get("plotly_chart") and "qc_frozen" not in state
