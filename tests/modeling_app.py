"""AppTest actions shared by the Modeling navigation and workflow checks."""
import json

from streamlit.proto.WidgetStates_pb2 import WidgetState
from streamlit.testing.v1 import AppTest

from soil_mir.ui_navigation import section_key
from v08_baseline_data import ROOT, paired_inputs

PAGE = ROOT / "app/pages/2_Modeling.py"
HOME = ROOT / "app/Home.py"


def section(app, name, page="modeling"):
    app.button(key=section_key(page, name)).click().run()
    assert not app.exception


def button(app, label):
    return next(item for item in app.button if item.label == label)


def checked_app(tmp_path, monkeypatch, properties=("STC", "STN"), *, page=PAGE):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    spectra, reference = paired_inputs(tmp_path / "inputs", properties)
    app = AppTest.from_file(page, default_timeout=60)
    if page == HOME:
        app.run().switch_page("pages/2_Modeling.py")
    app.run()
    for name, path in (("spectra", spectra), ("reference", reference),
                       ("output", tmp_path / "results")):
        app.text_input(key=f"_rc6_value_soil_mir_{name}_input").set_value(str(path))
    button(app, "Check data").click().run()
    assert not app.exception and not app.error
    assert app.session_state["rc6_section_modeling"] == "Properties"
    return app


def property_table(app):
    return next(node for node in app.dataframe if "Train" in node.value)


def edit_properties(app, edits):
    editor = property_table(app)
    states = app._tree.get_widget_states()
    states.widgets.append(WidgetState(
        id=editor.proto.id,
        string_value=json.dumps({"edited_rows": edits, "added_rows": [], "deleted_rows": []}),
    ))
    app._run(states)
    assert not app.exception
