"""User-visible text says "optimization", not the OPUS term "General A"."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TERM = re.compile(r"General[ _]A\b")  # lower-case code identifiers are not shown
# Names kept only so runs saved before v0.8 still open and resume.
LEGACY = {"General A Candidates", "General_A_Splits"}


def visible_strings(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {
        id(node.body[0].value) for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and id(node) not in docstrings):
            yield node.lineno, node.value


def test_user_visible_text_does_not_say_general_a():
    found = []
    for path in sorted([*ROOT.glob("app/**/*.py"), *ROOT.glob("src/**/*.py")]):
        for line, text in visible_strings(path):
            if text not in LEGACY and TERM.search(text):
                found.append(f"{path.relative_to(ROOT)}:{line}: {text[:80]!r}")
    for path in sorted(ROOT.glob("src/**/*.mjs")) + sorted(ROOT.glob("src/**/*.html")):
        for line, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if TERM.search(text):
                found.append(f"{path.relative_to(ROOT)}:{line}")
    assert not found, ("Say 'optimization' instead of 'General A' in text users can see:\n"
                       + "\n".join(found))


def test_readme_names_general_a_once():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert len(TERM.findall(readme)) == 1
    assert "follows the\nOPUS QUANT2 General A procedure" in readme
