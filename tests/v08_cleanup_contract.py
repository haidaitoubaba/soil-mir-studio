"""Inspect Cleanup's component template, which AppTest cannot run as JavaScript."""
from collections import defaultdict
from dataclasses import dataclass, field
from html.parser import HTMLParser
import re

from v08_baseline_data import ROOT

WORKBENCH = ROOT / "src" / "soil_mir" / "cleanup" / "workbench"
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
             "meta", "param", "source", "track", "wbr"}
BULK_BUTTONS = {"Select all", "Unselect all"}


@dataclass
class Element:
    tag: str
    attributes: dict
    parents: tuple
    text: list = field(default_factory=list)

    @property
    def key(self):
        return self.attributes.get("id")

    @property
    def label(self):
        return " ".join("".join(self.text).split())


class Template(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.elements = []
        self.open = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        item = Element(tag, dict(attrs), tuple(self.open))
        self.elements.append(item)
        if tag not in VOID_TAGS:
            self.open.append(item)

    def handle_endtag(self, tag):
        for index in range(len(self.open) - 1, -1, -1):
            if self.open[index].tag == tag:
                del self.open[index:]
                break

    def handle_data(self, data):
        for item in reversed(self.open):
            if item.tag in {"button", "label", "legend"}:
                item.text.append(data)
                break
            if item.tag in {"select", "textarea"}:
                break


def cleanup_contract():
    template = Template((WORKBENCH / "workbench.html").read_text(encoding="utf-8"))
    tree = template.elements
    by_id = {item.key: item for item in tree if item.key}
    labels = {item.attributes["for"]: item.label for item in tree
              if item.tag == "label" and "for" in item.attributes}
    sections = defaultdict(set)
    common = set()
    violations = set()

    def within(item, parent):
        return any(candidate is parent for candidate in item.parents)

    def identity(item, label):
        kind = item.attributes.get("type", item.tag)
        return f"HTML {kind}", item.key, label

    def require_bulk(item, label):
        buttons = {candidate.label for candidate in tree
                   if candidate.tag == "button" and within(candidate, item)}
        for missing in BULK_BUTTONS - buttons:
            violations.add(f"HTML multi-selection | {item.key} | {label} | missing {missing}")

    for item in tree:
        if item.tag not in {"input", "select", "textarea"} or not item.key:
            continue
        parent_label = next((parent.label for parent in reversed(item.parents)
                             if parent.tag == "label"), "")
        label = (item.attributes.get("aria-label") or labels.get(item.key) or parent_label
                 or item.attributes.get("placeholder") or item.key)
        dialog = next((parent.key for parent in item.parents if parent.tag == "dialog"), None)
        if dialog:
            sections[f"cleanup/{dialog}"].add(identity(item, label))
        else:
            common.add(identity(item, label))
        if item.tag == "select" and "multiple" in item.attributes:
            scope = next((parent for parent in reversed(item.parents)
                          if parent.tag == "fieldset"), item)
            require_bulk(scope, label)

    # The property and scan rows are added by JavaScript. Check their actual
    # template scopes for the controls and include the data-driven lists.
    for key, section, script, rows in (
        ("new-properties", "new-session-dialog", "new-session.mjs", "new-property-rows"),
        ("auto-properties", "auto-dialog", "auto-cleanup.mjs", "auto-property-list"),
        ("table-panel", "review", "workbench.mjs", "table-body"),
    ):
        scope = by_id.get(key)
        source = (WORKBENCH / script).read_text(encoding="utf-8")
        if scope is None or rows not in by_id or not within(by_id[rows], scope):
            continue
        if not (re.search(r'\.type\s*=\s*"checkbox"', source) and f'"{rows}"' in source):
            continue
        label = next((item.label for item in tree
                      if item.tag == "legend" and within(item, scope)), "Select spectra")
        parameter = ("HTML multi-selection", rows, label)
        if section == "review":
            common.add(parameter)
        else:
            sections[f"cleanup/{section}"].add(parameter)
        require_bulk(scope, label)

    for scope in (item for item in tree if item.tag == "fieldset"):
        checkboxes = [item for item in tree if item.tag == "input"
                      and item.attributes.get("type") == "checkbox" and within(item, scope)]
        if len(checkboxes) > 1:
            require_bulk(scope, scope.attributes.get("aria-label") or scope.key)
    for item in tree:
        if item.tag == "button" and (item.key or "").startswith("stage-"):
            sections[f"cleanup/{item.label}"].update(common if item.label != "Export" else ())
    return sections, violations
