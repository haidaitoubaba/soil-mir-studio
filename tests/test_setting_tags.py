"""Setting tags read from file names: a tag joins a scan to its sample under a new setting."""
import pytest

from soil_mir.qc import Scan, group_filenames
from soil_mir.services.qc_manifest import (
    detect_expected, group_setting, resolve_groups, tag_candidates,
)
from soil_mir.setting_tags import detect_tags, setting_label, setting_sort_key, split_setting


def _keys(groups):
    return {key: sorted(scan.filename for scan in scans) for key, scans in groups.items()}


def test_setting_labels_and_order():
    assert setting_label("PerkinElmer") == "PerkinElmer"
    assert setting_label("PerkinElmer", "noCO2") == "PerkinElmer · noCO2"
    assert split_setting("PerkinElmer · noCO2") == ("PerkinElmer", "noCO2")
    assert split_setting("Bruker") == ("Bruker", "")
    labels = ["PerkinElmer · noCO2", "CSV", "PerkinElmer", "Bruker · whole", "Bruker",
              "Bruker · Well"]
    assert sorted(labels, key=setting_sort_key) == [
        "Bruker", "Bruker · Well", "Bruker · whole", "PerkinElmer", "PerkinElmer · noCO2", "CSV",
    ]
    assert group_setting("NSDA-1030 [PerkinElmer · noCO2]") == "PerkinElmer · noCO2"
    assert group_setting("NSDA-1030 [Bruker]") == "Bruker"
    assert group_setting("NSDA-1030") is None
    assert group_setting("NSDA-1030 [other]") is None


def test_dash_and_underscore_tags_join_their_sample():
    names = ["NSDA-1030_1.sp", "NSDA-1030_2.sp", "NSDA-1030-noCO2_1.sp", "NSDA-1030_noCO2_2.sp",
             "NSDA-1030_1_D4.0", "NSDA-1030_well_1_D4.0", "NSDA-1031_1.sp"]
    groups, unmatched, _ = resolve_groups(names, "Auto")
    assert not unmatched
    assert _keys(groups) == {
        "NSDA-1030 [Bruker]": ["NSDA-1030_1_D4.0"],
        "NSDA-1030 [Bruker · well]": ["NSDA-1030_well_1_D4.0"],
        "NSDA-1030 [PerkinElmer]": ["NSDA-1030_1.sp", "NSDA-1030_2.sp"],
        "NSDA-1030 [PerkinElmer · noCO2]": ["NSDA-1030-noCO2_1.sp", "NSDA-1030_noCO2_2.sp"],
        "NSDA-1031 [PerkinElmer]": ["NSDA-1031_1.sp"],
    }
    tagged = groups["NSDA-1030 [PerkinElmer · noCO2]"]
    assert {(scan.sample, scan.tag, scan.replicate) for scan in tagged} == {
        ("NSDA-1030", "noCO2", 1), ("NSDA-1030", "noCO2", 2)}
    assert tag_candidates(names, "Auto") == {"noCO2": 2, "well": 1}


def test_names_without_a_tagged_counterpart_are_never_split():
    # NSDA is not a sample; pure digits never split; a pure-digit remainder is no tag.
    names = ["NSDA-1030_1.sp", "NSDA-1031_1.sp", "253331XS01.0", "25333XS01.0",
             "S-1_1.sp", "S-1-2_1.sp"]
    groups, _, _ = resolve_groups(names, "Auto")
    # Bruker and PerkinElmer scans in one folder are split by setting, but no tag is found.
    assert {scan.sample for scans in groups.values() for scan in scans} == {
        "NSDA-1030", "NSDA-1031", "253331", "25333", "S-1", "S-1-2"}
    assert all(scan.tag == "" for scans in groups.values() for scan in scans)
    assert tag_candidates(names, "Auto") == {}


def test_letter_digit_boundary_tags_usda_names():
    names = ["25333XS01.0", "25333XS02.0", "25333noCO2XS01.0", "253331XS01.0"]
    groups, _, _ = resolve_groups(names, "Auto")
    assert _keys(groups) == {
        "25333 [Bruker]": ["25333XS01.0", "25333XS02.0"],
        "25333 [Bruker · noCO2]": ["25333noCO2XS01.0"],
        "253331 [Bruker]": ["253331XS01.0"],
    }


def test_tag_without_untagged_sample_stays_its_own_sample():
    names = ["NSDA-2000-noCO2_1.sp", "NSDA-2000-noCO2_2.sp", "NSDA-1030_1.sp"]
    groups, _, _ = resolve_groups(names, "Auto")
    assert set(groups) == {"NSDA-2000-noCO2", "NSDA-1030"}


def test_nested_tag_uses_the_untagged_sample():
    names = ["NSDA-1030_1.sp", "NSDA-1030-noCO2_1.sp", "NSDA-1030-noCO2-8scans_1.sp"]
    groups, _, _ = resolve_groups(names, "Auto")
    assert _keys(groups) == {
        "NSDA-1030 [PerkinElmer]": ["NSDA-1030_1.sp"],
        "NSDA-1030 [PerkinElmer · noCO2]": ["NSDA-1030-noCO2_1.sp"],
        "NSDA-1030 [PerkinElmer · noCO2-8scans]": ["NSDA-1030-noCO2-8scans_1.sp"],
    }


def test_unticked_tag_returns_to_the_sample_name():
    names = ["NSDA-1030_1.sp", "NSDA-1030-noCO2_1.sp", "NSDA-1030_1_D4.0", "NSDA-1030_well_1_D4.0"]
    groups, _, _ = resolve_groups(names, "Auto", disabled_tags={"noCO2"})
    assert _keys(groups) == {
        "NSDA-1030 [Bruker]": ["NSDA-1030_1_D4.0"],
        "NSDA-1030 [Bruker · well]": ["NSDA-1030_well_1_D4.0"],
        "NSDA-1030 [PerkinElmer]": ["NSDA-1030_1.sp"],
        "NSDA-1030-noCO2 [PerkinElmer]": ["NSDA-1030-noCO2_1.sp"],
    }
    # Unticked tags are still offered so they can be ticked again.
    assert tag_candidates(names, "Auto") == {"noCO2": 1, "well": 1}
    only_sp = ["NSDA-1030_1.sp", "NSDA-1030-noCO2_1.sp"]
    groups, _, _ = resolve_groups(only_sp, "Auto", disabled_tags={"noCO2"})
    assert set(groups) == {"NSDA-1030", "NSDA-1030-noCO2"}


def test_custom_template_setting_field_is_optional_and_not_guessed():
    names = ["NSDA-1030_1.sp", "NSDA-1030-noCO2_2.sp", "NSDA-1030_noCO2_3.sp"]
    pattern = "{sample}-{setting}_{rep}"
    groups, unmatched, detected = group_filenames(names, pattern)
    assert not unmatched and detected == pattern
    scans = {scan.filename: (scan.sample, scan.tag) for s in groups.values() for scan in s}
    assert scans == {
        "NSDA-1030_1.sp": ("NSDA-1030", ""),
        "NSDA-1030-noCO2_2.sp": ("NSDA-1030", "noCO2"),
        # The template declares the tag after "-"; no automatic guessing with {setting}.
        "NSDA-1030_noCO2_3.sp": ("NSDA-1030_noCO2", ""),
    }
    resolved, _, _ = resolve_groups(names, pattern)
    assert set(resolved) == {"NSDA-1030 [PerkinElmer]", "NSDA-1030 [PerkinElmer · noCO2]",
                             "NSDA-1030_noCO2 [PerkinElmer]"}
    # A digit-only remainder is not a setting under the template either.
    plain, _, _ = group_filenames(["NSDA-1030_1.sp"], pattern)
    assert list(plain) == ["NSDA-1030"]


def test_custom_regex_setting_group():
    pattern = r"(?P<sample>[0-9]+)(?P<setting>[A-Za-z][A-Za-z0-9]*)?XS(?P<replicate>[0-9]+)"
    names = ["25333XS01.0", "25333noCO2XS01.0"]
    groups, unmatched, _ = resolve_groups(names, pattern)
    assert not unmatched
    assert _keys(groups) == {"25333 [Bruker]": ["25333XS01.0"],
                             "25333 [Bruker · noCO2]": ["25333noCO2XS01.0"]}


def test_custom_pattern_without_setting_uses_the_automatic_rule():
    names = ["NSDA-1030_1.sp", "NSDA-1030-noCO2_1.sp"]
    groups, _, _ = resolve_groups(names, "{sample}_{rep}")
    assert set(groups) == {"NSDA-1030 [PerkinElmer]", "NSDA-1030 [PerkinElmer · noCO2]"}


@pytest.mark.parametrize("template", [
    "{sample}{setting}XS{rep}", "{sample}-{setting}-{setting}_{rep}"])
def test_invalid_setting_templates(template):
    with pytest.raises(ValueError):
        group_filenames(["25333noCO2XS01.0"], template)


def test_mapping_assigns_samples_without_tags():
    names = ["NSDA-1030_1.sp", "NSDA-1030-noCO2_1.sp"]
    mapping = {name: {"sample": name.split("_")[0], "replicate": 1, "well": ""} for name in names}
    groups, _, detected = resolve_groups(names, "Auto", mapping)
    assert detected == "Explicit mapping"
    assert set(groups) == {"NSDA-1030", "NSDA-1030-noCO2"}


def test_detect_tags_keeps_explicit_tags_and_counts():
    groups = {
        "A": [Scan("A_1.sp", "A", 1)],
        "A-x": [Scan("A-x_1.sp", "A-x", 1)],
        "A ": [Scan("A-y_1.sp", "A", 1, tag="y")],
    }
    regrouped, counts = detect_tags(groups)
    assert counts == {"x": 1, "y": 1}
    assert sorted((s.filename, s.sample, s.tag) for scans in regrouped.values() for s in scans) == [
        ("A-x_1.sp", "A", "x"), ("A-y_1.sp", "A", "y"), ("A_1.sp", "A", "")]


def test_expected_replicates_are_guessed_per_setting():
    names = [f"NSDA-{n}_{r}.sp" for n in (1, 2) for r in (1, 2, 3)]
    names += [f"NSDA-{n}-noCO2_{r}.sp" for n in (1, 2) for r in (1, 2)]
    names += [f"NSDA-{n}_{r}_A{r}.0" for n in (1, 2) for r in (1, 2, 3, 4)]
    groups, _, _ = resolve_groups(names, "Auto")
    guesses = detect_expected(groups)
    assert {key: guess.count for key, guess in guesses.items()} == {
        "Bruker": 4, "PerkinElmer": 3, "PerkinElmer · noCO2": 2}
