import json
import re
import tomllib
from pathlib import Path

import pytest
from openpyxl import load_workbook
from PIL import Image
from streamlit import config
from streamlit.testing.v1 import AppTest

from soil_mir.services.metric_guide import BAND_COLORS, BAND_EXCEL_FILLS

ROOT = Path(__file__).resolve().parents[1]


def _rgb(color):
    return tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))


def _luminance(rgb):
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return sum(c * weight for c, weight in zip(linear, (0.2126, 0.7152, 0.0722)))


def _contrast(a, b):
    low, high = sorted((_luminance(a), _luminance(b)))
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize(
    ("mode", "primary", "surface", "sidebar", "panel", "text", "muted", "border", "accent", "statuses"),
    [
        ("light", "#28654C", "#F3F6F4", "#EAF0EC", "#FFFFFF", "#20312B", "#52645B",
         "#D6E2DA", "#28654C", ("#28654C", "#855410", "#A33F37", "#54665E")),
        ("dark", "#3D785A", "#121A17", "#1C2824", "#17211D", "#E4ECE8", "#A9BDB1",
         "#33473D", "#9BD2B2", ("#A2D8B4", "#F0C276", "#F2A79C", "#BBCBC2")),
    ],
)
def test_config_uses_supported_design_palette(
    mode, primary, surface, sidebar, panel, text, muted, border, accent, statuses,
):
    themes = tomllib.loads((ROOT / ".streamlit/config.toml").read_text())["theme"]
    options = config.get_config_options()
    assert "theme.font" in options
    assert themes["font"] == '"Avenir Next", "Segoe UI", system-ui, sans-serif'
    palette = {
        "primaryColor": primary, "backgroundColor": surface, "secondaryBackgroundColor": sidebar,
        "textColor": text, "linkColor": accent, "borderColor": border,
        "dataframeBorderColor": border, "dataframeHeaderBackgroundColor": panel,
        "dataframeHeaderTextColor": muted,
    }
    for name, value in zip(("green", "orange", "red", "gray"), statuses):
        palette[f"{name}Color"] = value
        palette[f"{name}TextColor"] = value
        for background in (surface, sidebar, panel):
            assert _contrast(_rgb(value), _rgb(background)) >= 4.5
    assert themes[mode] == {**palette, "sidebar": {"backgroundColor": sidebar}}
    assert all(f"theme.{mode}.{key}" in options for key in palette)
    assert f"theme.{mode}.sidebar.backgroundColor" in options
    assert _contrast(_rgb(accent), _rgb(surface)) >= 4.5


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_theme_and_ratio_band_contrast(mode):
    themes = tomllib.loads((ROOT / ".streamlit/config.toml").read_text())["theme"]
    assert "base" not in themes
    palette = themes[mode]
    text, primary, background, secondary = (
        _rgb(palette[name]) for name in (
            "textColor", "primaryColor", "backgroundColor", "secondaryBackgroundColor",
        )
    )
    assert _contrast(_rgb("#FFFFFF"), primary) >= 4.5
    if mode == "dark":
        assert _contrast(primary, background) >= 3
    else:
        assert palette["primaryColor"] == "#28654C"
    for surface in (background, secondary):
        assert _contrast(text, surface) >= 7
        for band, fill in BAND_COLORS.items():
            assert fill.startswith("rgba(")
            r, g, b, alpha = map(float, fill[5:-1].split(","))
            composite = tuple(alpha * c / 255 + (1 - alpha) * bg
                              for c, bg in zip((r, g, b), surface))
            assert _contrast(text, composite) >= 4.5, band


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_cleanup_component_receives_theme(mode):
    app = AppTest.from_file(ROOT / "app/pages/1_Cleanup.py", default_timeout=60)
    app.context["theme"] = mode
    app.run()
    assert not app.exception
    component, = app.get("bidi_component")
    assert json.loads(component.proto.json)["theme"] == mode
    assert 'id="appearance"' not in component.proto.html_content
    assert "mir-cleanup-pca-theme" not in component.proto.js_content


def _export_in_theme(directory):
    from pathlib import Path

    import matplotlib as mpl
    import pandas as pd
    import streamlit as st

    from soil_mir.cleanup.export_figures import write_figures
    from soil_mir.services.metric_guide import BAND_COLUMN, RATIO_COLUMN
    from soil_mir.services.spectral_qc import report_bytes
    from soil_mir.reporting import _export_validation_plots

    folder = Path(directory)
    rows = [
        {"File Name": f"{i}.0", "Reference Value": i, "Calibration Prediction": i + 0.1,
         "Transformed Reference": i, "Transformed Prediction": i + 0.1,
         "Diagnostic Rank": 1, "Preprocessing": "Raw Spectra"}
        for i in (1, 2)
    ]
    prop = {
        "rows": [{"scores": [i, i], "status": "Retained", "sample": str(i), "reference": i}
                 for i in (1, 2)],
        "variance": [80., 20.], "round": 1, "decisions": {},
        "diagnostics": {half: {"rows": rows} for half in ("A", "B")},
        "config": {"transform": "Identity", "units": "%"},
    }
    properties = {"SOC": prop}
    validation = {
        "property": "SOC", "method": "Test",
        "predictions": pd.DataFrame({"Measured": [1., 2.], "Predicted": [1.1, 2.1]}),
    }
    defaults = {"pdf.compression": 0}
    if st.context.theme.type == "dark":
        defaults.update({"figure.facecolor": "black", "savefig.facecolor": "black"})
    with mpl.rc_context(defaults):
        write_figures({"properties": properties}, properties, folder)
        _export_validation_plots(validation, folder / "Validation.pdf")
    frame = pd.DataFrame({
        "Sample": ["A", "B", "C"], RATIO_COLUMN: [1., 2., 4.],
        BAND_COLUMN: ["Consistent", "Systematic offset", "Large difference"],
    })
    (folder / "QC.xlsx").write_bytes(report_bytes({"QC": frame}))


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_exports_keep_white_backgrounds_and_fixed_excel_fills(tmp_path, mode):
    app = AppTest.from_function(_export_in_theme, args=(str(tmp_path),), default_timeout=60)
    app.context["theme"] = mode
    app.run()
    assert not app.exception

    pngs = list(tmp_path.glob("*.png"))
    assert len(pngs) == 5
    for path in pngs:
        with Image.open(path) as rendered:
            assert rendered.convert("RGBA").getpixel((0, 0)) == (255, 255, 255, 255)

    for name, pages in (("PCA_report", 1), ("Calibration_report", 4), ("Validation", 3)):
        pdf = (tmp_path / f"{name}.pdf").read_bytes()
        assert len(re.findall(rb"/Type /Page\b", pdf)) == pages
        # The first path in each uncompressed page stream is the white figure patch.
        white_patches = re.findall(rb"stream\n/DeviceRGB CS\n/DeviceRGB cs\n1 j\n1 g\b", pdf)
        assert len(white_patches) == pages

    sheet = load_workbook(tmp_path / "QC.xlsx")["QC"]
    assert sheet.max_row == 4
    for sample, ratio, band in sheet.iter_rows(min_row=2):
        assert sample.fill.patternType is None
        assert ratio.fill.fgColor.rgb[-6:] == BAND_EXCEL_FILLS[band.value]
        assert band.fill.fgColor.rgb[-6:] == BAND_EXCEL_FILLS[band.value]
