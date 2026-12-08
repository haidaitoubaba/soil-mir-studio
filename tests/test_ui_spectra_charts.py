import numpy as np

from soil_mir.services.metric_guide import REGION_NOTES
from soil_mir.ui_spectra_charts import (
    SAMPLE_AVERAGE, clip_spectra, difference_chart, region_ranges, sample_overlay_chart,
    spectra_frame,
)


def test_spectra_frame_keeps_file_order_and_native_wavenumber_grids():
    frame = spectra_frame({
        "A.0": (np.array([550, 500, 450]), np.array([1., 2., 3.])),
        "A.sp": (np.array([500, 600]), np.array([.5, 1.])),
    })
    assert frame.columns.tolist() == ["File", "Wavenumber", "Value"]
    assert list(frame.itertuples(index=False, name=None)) == [
        ("A.0", 550, 1.), ("A.0", 500, 2.), ("A.0", 450, 3.),
        ("A.sp", 500, .5), ("A.sp", 600, 1.),
    ]
    clipped = clip_spectra(frame, (500, 550))
    assert clipped["Wavenumber"].tolist() == [550, 500, 500]
    assert clip_spectra(frame, (501, 549)).empty
    assert clip_spectra(spectra_frame({}), (450, 600)).columns.tolist() == frame.columns.tolist()


def test_region_choices_clip_to_data_and_label_overlapping_regions():
    choices = region_ranges(((3600, 4000), (600, 1500), (400, 600), (900, 2200)),
                            (475, 1250))
    assert choices == {
        (600, 1500): ((600, 1250), f"600–1250 cm⁻¹ — {REGION_NOTES[600, 1500]}"),
        (400, 600): ((475, 600), f"475–600 cm⁻¹ — {REGION_NOTES[400, 600]}"),
        (900, 2200): ((900, 1250), "900–1250 cm⁻¹ — Batch QC region"),
    }
    assert region_ranges(((2800, 3000),), (475, 1250)) == {}


def test_theme_coloured_spectra_use_svg_to_inherit_text_colour():
    axis = np.array([600., 601.])
    values = np.array([0.1, 0.2])
    spectrum = spectra_frame({"File": (axis, values)})
    average = spectra_frame({"File": (axis, values), SAMPLE_AVERAGE: (axis, values)})
    specs = [
        difference_chart(spectrum, "Instrument means", "Absorbance (AU)").to_dict(),
        sample_overlay_chart(average, "Sample", "Absorbance (AU)", ["File"], None).to_dict(),
    ]
    for spec in specs:
        assert spec["usermeta"]["embedOptions"]["renderer"] == "svg"
    assert "usermeta" not in sample_overlay_chart(
        spectrum, "Sample", "Absorbance (AU)", ["File"], None,
    ).to_dict()
