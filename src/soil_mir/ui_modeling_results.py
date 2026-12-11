"""Validation results, final model selection, and exports for Modeling."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd
import streamlit as st
from soil_mir.ui_tables import show_table

from soil_mir.ui_state import remember_widget, request_section, reset_remembered, section_navigation
from soil_mir.services.run_alias import alias_info, run_display_label

from soil_mir.methods import (
    validation_method_label,
)

from soil_mir.plotting import selected_rank_path
from soil_mir.rank_selection import MANUAL_RANK_NOTE, rank_selection_for_result
from soil_mir.general_a_settings import GENERAL_A_METHODS, is_general_a_version, method_option_label
from soil_mir.reporting import read_run_manifest
from soil_mir.services.model_catalog import catalog_options, list_model_catalog
from soil_mir.services.projects import protect_spectra
from soil_mir.ui_models import use_in_predict
from soil_mir.ui_validation_charts import (
    show_measured_vs_predicted,
    show_residual_distribution,
    show_residuals,
)
from soil_mir.ui_projects import known_spectra_folders, project_folder, show_output_directory
from soil_mir.regions import (
    build_tolerance_comparison,
)
from soil_mir.services.history import (
    load_run_config,
)
from soil_mir.services.local_paths import (
    open_local_folder,
)
from soil_mir.services.refit import (
    refit_saved_run_rank,
)

def rank_pick_key(run_key, property_name, method):
    return f"modeling_rank_pick_{run_key}_{property_name}_{method}"


def _rank_chart(table):
    import altair as alt

    long = table.melt("Rank", ["RMSEE", "RMSECV"], var_name="Statistic", value_name="Error")
    lines = alt.Chart(long).mark_line(point=True).encode(
        x=alt.X("Rank:Q", axis=alt.Axis(tickMinStep=1)),
        y=alt.Y("Error:Q", title="RMSEE / RMSECV"),
        color=alt.Color("Statistic:N", sort=["RMSEE", "RMSECV"], title=None),
        tooltip=["Rank", "Statistic", alt.Tooltip("Error:Q", format=".4g")],
    )
    recommended = table.loc[table["Recommended"], ["Rank"]]
    rule = alt.Chart(recommended).mark_rule(strokeDash=[4, 4], color="gray").encode(
        x="Rank:Q", tooltip=[alt.Tooltip("Rank:Q", title="Recommended rank")],
    )
    return (lines + rule).properties(height=320)


def render_rank_selection(result, final_settings, pick_key):
    """RMSEE and RMSECV per rank for the final model; a row click fills Rank to save."""
    if not is_general_a_version(result.get("config", {}).get("algorithm_version")):
        selected_path = selected_rank_path(result["final_search"], final_settings)
        if not selected_path.empty:
            st.subheader("Selected model rank path")
            st.line_chart(selected_path, x="Rank", y="RMSECV")
        return
    try:
        table = rank_selection_for_result(result).copy()
    except ValueError as exc:
        st.info(f"The rank table is not available for this run. {exc}")
        return
    table["Recommended"] = table["Recommended"].astype(bool)
    st.subheader("Choosing the rank")
    scale = table.attrs.get("Scale") or result.get("model_metadata", {}).get("scoring_scale")
    unit = ("Errors are in original units." if scale == "original"
            else "Errors are on the model's response scale.")
    st.caption(
        "Final model only: its fit to the calibration spectra (RMSEE) compared with its own "
        "internal cross-validation (RMSECV). The dashed line marks the recommended rank "
        f"(OPUS F-test). {unit}"
    )
    st.altair_chart(_rank_chart(table), use_container_width=True)
    shown = table.rename(columns={"RMSE diff": "RMSE diff (CV − cal)",
                                  "RPD diff": "RPD diff (CV − cal)"})
    styled = shown.style.apply(
        lambda row: ["font-weight: bold; background-color: rgba(255, 196, 0, 0.18)"
                     if row["Recommended"] else "" for _ in row], axis=1,
    ).format({column: "{:.4g}" for column in shown.columns
              if column not in ("Rank", "Recommended")})
    event = st.dataframe(
        styled, hide_index=True, use_container_width=True, on_select="rerun",
        selection_mode="single-row", key=f"{pick_key}_table" if pick_key else None,
    )
    if pick_key is None:
        st.caption("Open the run from Run History to refit and save a model at another rank.")
        return
    rows = event.selection.rows if event is not None else []
    if rows:
        st.session_state[pick_key] = int(table["Rank"].iloc[rows[0]])
    picked = st.session_state.get(pick_key)
    if picked:
        st.caption(f"Rank to save is set to {picked} in Overview › Refit and save a final model.")
    else:
        st.caption("Select a row to use its rank in Overview › Refit and save a final model.")


def _show_validation_comparison(results):
    summary_rows = []
    for result in results.values():
        summary = result["summary"].set_index(
            "Metric"
        )
        final_settings = result[
            "final_settings"
        ]
        summary_rows.append(
            {
                "Property": result["property"],
                "Method": validation_method_label(
                    result["method"]
                ),
                "R²": float(
                    summary.loc["R2", "Value"]
                ),
                "RMSE": float(
                    summary.loc["RMSE", "Value"]
                ),
                "RPIQ": float(
                    summary.loc["RPIQ", "Value"]
                ),
                "Bias": float(
                    summary.loc["Bias", "Value"]
                ),
                "RPD": float(
                    summary["Value"].get("RPD", float("nan"))
                ),
                "MAE": float(
                    summary["Value"].get("MAE", float("nan"))
                ),
                "CCC": float(
                    summary["Value"].get("CCC", float("nan"))
                ),
                "Final preprocessing": (
                    final_settings[
                        "Preprocessing"
                    ]
                ),
                "Final region": (
                    final_settings["Region"]
                ),
                "Final rank": int(
                    final_settings["Rank"]
                ),
                "Validation samples": int(
                    result[
                        "unique_validation_samples"
                    ]
                ),
                "Elapsed (s)": round(
                    float(
                        result["elapsed_seconds"]
                    ),
                    1,
                ),
            }
        )

    show_table(
        pd.DataFrame(summary_rows),
        use_container_width=True,
        hide_index=True,
    )


def render_results():
    section = section_navigation("modeling_results")
    results = st.session_state.get(
        "soil_mir_results"
    )
    if not results:
        st.warning(
            "No validation run is available in this session."
        )
        st.stop()

    last_run = st.session_state.get(
        "soil_mir_last_run_dir"
    )
    if last_run:
        try:
            saved_qc = load_run_config(last_run).get("qc_manifest")
            if saved_qc:
                st.caption(f"Frozen spectral QC selection: {saved_qc['manifest_id']}")
        except (OSError, ValueError, KeyError):
            pass
        alias, alias_error = alias_info({"run_dir": last_run})
        st.caption(f"Run: {run_display_label(Path(last_run).name, alias)}")
        if alias_error:
            st.warning(f"Run display name unavailable: {alias_error}")
        refit_ready = show_output_directory(last_run, "Run artifacts", *known_spectra_folders(),
                                            allow_missing=False)

    run_key = hashlib.sha256(str(last_run or "session").encode()).hexdigest()[:16]
    property_options = list(dict.fromkeys(item["property"] for item in results.values()))
    selected_property = remember_widget(
        st, "selectbox", "Soil property", key=f"result_property_{run_key}",
        options=property_options,
    )
    method_options = list(dict.fromkeys(
        item["method"] for item in results.values() if item["property"] == selected_property
    ))
    selected_method = remember_widget(
        st, "selectbox", "Validation method", key=f"result_method_{run_key}_{selected_property}",
        options=method_options, format_func=validation_method_label,
    )
    result = next(item for item in results.values()
                  if item["property"] == selected_property and item["method"] == selected_method)
    method_label = validation_method_label(result["method"])
    final_settings = result["final_settings"]
    if section == "Overview":
        st.markdown(
            f"**{selected_property} · {method_label}** was evaluated on "
            f"{result['unique_validation_samples']} held-out samples."
        )
        summary = result["summary"].set_index("Metric")
        a, b, c, d = st.columns(4)
        a.metric(
            "R²",
            f"{summary.loc['R2', 'Value']:.3f}",
        )
        b.metric(
            "RMSE",
            f"{summary.loc['RMSE', 'Value']:.4g}",
        )
        c.metric(
            "RPIQ",
            f"{summary.loc['RPIQ', 'Value']:.3f}",
        )
        d.metric(
            "Bias",
            f"{summary.loc['Bias', 'Value']:.4g}",
        )
        # Older saved runs only contain the original four metrics.
        extra_metrics = (
            ("RPD", ".3f"),
            ("MAE", ".4g"),
            ("CCC", ".3f"),
        )
        for column, (metric, precision) in zip(
            st.columns(3),
            extra_metrics,
        ):
            value = summary["Value"].get(metric, float("nan"))
            column.metric(
                metric,
                f"{value:{precision}}" if pd.notna(value) else "N/A",
            )

        st.info(
            "Validation metrics come from outer predictions. "
            "Final model settings are selected separately on "
            "all eligible data and are not themselves a held-out score."
        )

        with st.expander("Validation comparison"):
            _show_validation_comparison(results)

        final_settings = result[
            "final_settings"
        ]
        st.write(
            "**Final model:** "
            f"{final_settings['Preprocessing']} | "
            f"{final_settings['Region']} | "
            f"rank {int(final_settings['Rank'])}"
        )
        split_info = result.get(
            "split_info",
            {},
        )
        if "group_stratification_used" in split_info:
            group_setting = (
                "Required"
                if result["method"] == "logo"
                else (
                    "Enabled"
                    if result.get(
                        "config",
                        {},
                    ).get(
                        "use_group_stratification",
                        True,
                    )
                    else "Disabled"
                )
            )
            outer_used = (
                "Yes"
                if split_info.get(
                    "group_stratification_used",
                    False,
                )
                else "No"
            )
            inner_used = (
                "Yes"
                if split_info.get(
                    "inner_group_stratification_used",
                    False,
                )
                else "No"
            )
            st.caption(
                f"Group setting: **{group_setting}** · "
                f"outer Group stratification used: **{outer_used}** · "
                f"inner CV Group stratification used: **{inner_used}**"
            )

        if "final_search" not in result:
            return
        with st.expander("Final calibration details"):
            if is_general_a_version(result.get("config", {}).get("algorithm_version")):
                model = result.get("final_model") or {}
                settings = result["final_settings"]
                trials = model.get("general_a_trials", result.get("general_a_trials", pd.DataFrame()))
                windows = model.get("window_comparison", result.get("window_comparison", pd.DataFrame()))
                roster = model.get(
                    "inner_fold_assignments", result.get("inner_fold_assignments", pd.DataFrame())
                )
                metadata = model or result.get("model_metadata", {})
                step = metadata.get("grid_step_cm1")
                window = metadata.get("selected_sg_window")
                requested_window = metadata.get("selected_requested_sg_window")
                if window and requested_window and requested_window != window:
                    st.caption(f"The selected recipe uses {window} points for the "
                               f"global request of {requested_window} points.")
                if metadata.get("smoothing_applicable", True) and step and window and window > 1:
                    st.caption(
                        f"Final grid spacing {step:.4f} cm⁻¹ · {window} points span "
                        f"{(window - 1) * step:.3f} cm⁻¹ on the method grid."
                    )
                elif metadata.get("smoothing_applicable") is False:
                    st.caption("Smoothing is inapplicable to the selected preprocessing.")
                if "requested_max_rank" in metadata:
                    st.caption(f"Requested maximum rank {metadata['requested_max_rank']} · "
                               f"evaluated up to {metadata.get('effective_max_rank', '—')} "
                               "for the selected candidate.")
                cols = st.columns(3)
                for col, (label, field) in zip(
                    cols,
                    (
                        ("Optimization rank", "optimization_rank"),
                        ("Validation recommended rank", "recommended_rank"),
                        ("Saved rank", "selected_rank"),
                    ),
                ):
                    col.metric(label, metadata.get(field, settings.get("Rank", "—")))
                if (metadata.get("rank_chosen_manually")
                        or metadata.get("selected_rank", metadata.get("recommended_rank"))
                        != metadata.get("recommended_rank")):
                    st.caption(MANUAL_RANK_NOTE)
                scoring = metadata.get("scoring_unit", "spectrum")
                st.caption(
                    "App extension · inverse-transformed, soil-level PRESS in original units."
                    if scoring == "soil"
                    else "Optimization · method-scale PRESS per validation spectrum."
                )
                if model.get("contains_app_extensions") or metadata.get("contains_app_extensions"):
                    st.caption("The optimization included App extension preprocessing.")
                st.subheader("Optimization steps")
                show_table(trials, use_container_width=True, hide_index=True)
                if len(windows) > 1:
                    st.subheader("Smoothing window comparison")
                    show_table(windows, use_container_width=True, hide_index=True)
                st.subheader("Rank curves and calibration roster")
                show_table(result["final_search"], use_container_width=True, hide_index=True)
                show_table(roster, use_container_width=True, hide_index=True)
                if last_run:
                    st.subheader("Refit and save a final model")
                    selection_key = f"saved_refit_{run_key}_{selected_property}_{selected_method}"
                    picked = st.session_state.get(
                        rank_pick_key(run_key, selected_property, selected_method))
                    with st.form(f"refit_{run_key}_{selected_property}_{result['method']}"):
                        save_rank = st.number_input(
                            "Rank to save (0 uses the validation recommendation)",
                            min_value=0,
                            max_value=int(metadata.get("requested_max_rank", settings["Rank"])),
                            value=int(picked or 0),
                            help="Diagnostics › Rank & splits compares the ranks; "
                                 "selecting a row there fills this field.",
                        )
                        prep = st.selectbox(
                            "Final preprocessing", ["Optimization winner", *GENERAL_A_METHODS],
                            format_func=lambda m: m if m == "Optimization winner"
                            else method_option_label(m),
                        )
                        regions = st.text_area("Final regions (optional, one high low pair per line)")
                        exclusions = st.text_area(
                            "Calibration scans to exclude (optional, one ID per line)"
                        )
                        reason = st.text_input("Adjustment note")
                        submitted = st.form_submit_button("Fit and save final model",
                                                          disabled=not refit_ready)
                    if submitted:
                        try:
                            pairs = [
                                [float(v) for v in row.split()]
                                for row in regions.splitlines()
                                if row.strip()
                            ]
                            if any(len(row) != 2 for row in pairs):
                                raise ValueError(
                                    "Each spectral region needs a high and a low wavenumber."
                                )
                            if project_folder("results"):
                                config = load_run_config(last_run)
                                sources = (*known_spectra_folders(), config.get("spectra_dir"))
                                protect_spectra(last_run, *sources)
                                cache = Path(config.get("output_dir") or Path(last_run).parent)
                                protect_spectra(cache / ".soil_mir_cache", *sources)
                            refit = refit_saved_run_rank(
                                last_run,
                                property_name=selected_property,
                                method=result["method"],
                                saved_rank=int(save_rank) or None,
                                fixed_preprocessing=None if prep == "Optimization winner" else prep,
                                fixed_regions_cm1=pairs or None,
                                excluded_scans=[
                                    n.strip() for n in exclusions.splitlines() if n.strip()
                                ],
                                reason=reason,
                            )
                        except (OSError, ValueError, RuntimeError) as exc:
                            st.error(str(exc))
                        else:
                            saved_path = str(Path(refit["artifacts"]["model"]).resolve())
                            reset_remembered(selection_key, saved_path)
                            st.success(f"Saved final refit: {saved_path}")
                    run_dir = Path(last_run).resolve()
                    try:
                        catalog = list_model_catalog(run_dir.parent, [read_run_manifest(run_dir)])
                    except (OSError, ValueError) as exc:
                        st.warning(f"Cannot read saved refits: {exc}")
                        catalog = []
                    refits = {item["path"]: item for item in catalog_options(
                        catalog, run_dir.name, selected_property, selected_method
                    ) if item["model_role"] == "final_only_refit"}
                    if refits:
                        selected = remember_widget(
                            st, "selectbox", "Saved refit for prediction", key=selection_key,
                            options=list(refits), format_func=lambda path: refits[path]["variant"],
                        )
                        item = refits[selected]
                        saved = item["final_model"]
                        st.write(f"{selected_property} · {saved.get('preprocessing', '—')} · "
                                 f"saved rank {saved.get('rank', '—')}")
                        st.code(selected)
                        st.caption("Outer-validation metrics belong to the original run.")
                        if item.get("rank_chosen_manually"):
                            st.caption(MANUAL_RANK_NOTE)
                        if st.button("Use this refit in Predict"):
                            use_in_predict(item)
            else:
                table = result.get("tolerance_comparison")
                if table is None:
                    table = build_tolerance_comparison(
                        result["final_search"],
                        float(result.get("config", {}).get("rmsecv_tolerance_pct", 0.0)),
                    )
                st.subheader("Historical tolerance comparison")
                show_table(table, use_container_width=True, hide_index=True)
                st.caption("Use this run’s settings from Run History to start a new calibration.")

    elif section == "Diagnostics":
        view = section_navigation("modeling_diagnostics", compact=True)
        predictions = result["predictions"]
        title = f"{result['property']} — {method_label}"
        if view == "Fit":
            show_measured_vs_predicted(
                predictions["Measured"], predictions["Predicted"], title=title,
                predicted_label="Validation predicted", key="modeling_fit",
            )
        elif view == "Residuals":
            show_residuals(
                predictions["Predicted"], predictions["Residual"], title=f"{title} residuals",
                predicted_label="Validation predicted", key="modeling_residuals",
            )
            show_residual_distribution(
                predictions["Residual"], title=f"{title} residual distribution",
                key="modeling_residual_distribution",
            )
        else:
            render_rank_selection(
                result, final_settings,
                rank_pick_key(run_key, selected_property, selected_method) if last_run else None,
            )

            folds = result["folds"]
            if "Validation RMSE" in folds.columns and folds["Validation RMSE"].notna().any():
                st.subheader("Outer-split RMSE")
                st.bar_chart(folds, x="Outer Split", y="Validation RMSE")

    elif section == "Detailed Results":
        view = section_navigation("modeling_detailed_results", compact=True)
        table_key = {
            "Validation predictions": "predictions",
            "Outer split details": "folds",
            "Final calibration search": "final_search",
        }[view]
        show_table(result[table_key], use_container_width=True, hide_index=True)

    elif section == "Export":
        if last_run:
            if st.button(
                "Open results folder",
                key="open_validation_results_folder",
                type="secondary",
            ):
                try:
                    open_local_folder(
                        last_run
                    )
                except Exception as exc:
                    st.error(
                        f"Could not open results folder: {exc}"
                    )
            comparison = st.session_state.get(
                "soil_mir_last_comparison"
            )
            if comparison:
                comparison_path = Path(comparison)
                if comparison_path.is_file():
                    st.download_button(
                        "Download validation comparison workbook",
                        data=comparison_path.read_bytes(),
                        file_name=comparison_path.name,
                        mime=(
                            "application/vnd.openxmlformats-"
                            "officedocument.spreadsheetml.sheet"
                        ),
                    )
        st.subheader(
            "Saved artifacts"
        )
        artifacts = result.get(
            "artifacts",
            {},
        )
        if artifacts:
            if not last_run or Path(artifacts["directory"]).resolve() != Path(last_run).resolve():
                st.code(artifacts["directory"])
            workbook = Path(
                artifacts["workbook"]
            )
            model = Path(
                artifacts["model"]
            )
            plots_pdf = Path(
                artifacts.get("plots_pdf", "")
            )
            metadata = Path(
                artifacts.get("metadata", "")
            )
            if workbook.is_file():
                st.download_button(
                    "Download results workbook",
                    data=workbook.read_bytes(),
                    file_name=workbook.name,
                    mime=(
                        "application/vnd.openxmlformats-"
                        "officedocument.spreadsheetml.sheet"
                    ),
                    key=(
                        f"workbook_{result['property']}_"
                        f"{result['method']}"
                    ),
                )
            if model.is_file():
                st.download_button(
                    "Download final model",
                    data=model.read_bytes(),
                    file_name=model.name,
                    mime="application/octet-stream",
                    key=(
                        f"model_{result['property']}_"
                        f"{result['method']}"
                    ),
                )
            if plots_pdf.is_file():
                st.download_button(
                    "Download validation plots PDF",
                    data=plots_pdf.read_bytes(),
                    file_name=plots_pdf.name,
                    mime="application/pdf",
                    key=(
                        f"plots_{result['property']}_"
                        f"{result['method']}"
                    ),
                )
            if metadata.is_file():
                st.download_button(
                    "Download model metadata",
                    data=metadata.read_bytes(),
                    file_name=metadata.name,
                    mime="application/json",
                    key=(
                        f"metadata_{result['property']}_"
                        f"{result['method']}"
                    ),
                )

            if model.is_file() and st.button("Use original final model in Predict"):
                if last_run:
                    use_in_predict({
                        "root": str(Path(last_run).resolve().parent), "run_id": Path(last_run).name,
                        "property": result["property"], "method": result["method"],
                        "path": str(model.resolve()), "model_role": "validated_final_model",
                    })
                else:
                    reset_remembered("predict_source", "Browse model file")
                    st.session_state.rc6_predict_manual_path = str(model.resolve())
                    st.session_state.pop("soil_mir_predict_selected_history_model", None)
                    st.session_state.pop("rc6_predict_incoming", None)
                    request_section("predict", "Model")
                    st.switch_page("pages/5_Predict.py")
