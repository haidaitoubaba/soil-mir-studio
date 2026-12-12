"""The single-file User Manual (User_Manual.html), built from docs/user-manual/*.md.

The Markdown files are the only source. The HTML embeds the pictures and styles, so it opens
offline by double-clicking. Links between chapters become links inside the page, using the same
heading anchors GitHub shows. The build stops if a link or picture points nowhere, or if a
picture in images/ is not used.

Release bundles carry the built file at their root; a source checkout builds it on demand.
"""
from __future__ import annotations

import base64
import html
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "user-manual"
EXAMPLE_DATA = SOURCE / "example-data"
FILE_NAME = "User_Manual.html"
BUNDLED = ROOT / FILE_NAME
BUILT = ROOT / "build" / FILE_NAME
CHAPTERS = ["README.md", *sorted(p.name for p in SOURCE.glob("[0-9][0-9]-*.md"))]

# The chapter each sidebar page opens in Help (ui_navigation.PAGES identifiers).
PAGE_CHAPTERS = {
    "home": "2-home-and-your-workspace",
    "qc": "4-spectral-qc",
    "cleanup": "5-cleanup",
    "modeling": "6-modeling",
    "predict": "7-predict",
    "history": "8-run-history",
}

LIST_ITEM = re.compile(r"^(\s*)([-*]|\d+\.)\s+(.*)$")
HEADING = re.compile(r"^(#{1,4})\s+(.*)$")
IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")


class ManualError(ValueError):
    """A broken link, a missing picture or Markdown the builder does not support."""


def slug(text):
    """GitHub's heading anchor: lower case, punctuation removed, spaces to hyphens."""
    text = re.sub(r"[*`]", "", text).strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


class Manual:
    def __init__(self, source=SOURCE):
        self.source = source
        self.texts = {name: (source / name).read_text(encoding="utf-8") for name in CHAPTERS}
        self.used_images = set()
        self.anchors = {}
        self.chapter_anchor = {}
        for name, text in self.texts.items():
            ids = [slug(m.group(2)) for m in map(HEADING.match, text.splitlines()) if m]
            self.anchors[name] = set(ids)
            self.chapter_anchor[name] = "top" if name == "README.md" else ids[0]

    # Inline Markdown -------------------------------------------------------------------
    def href(self, target, chapter):
        if re.match(r"^[a-z]+:", target):
            return target
        path, _, anchor = target.partition("#")
        name = path or chapter
        if name not in self.texts:
            raise ManualError(f"{chapter}: link to unknown file {target!r}")
        if anchor and anchor not in self.anchors[name]:
            raise ManualError(f"{chapter}: link to unknown heading {target!r}")
        return "#" + (anchor or self.chapter_anchor[name])

    def image(self, alt, target, chapter):
        path = self.source / target
        if not path.is_file():
            raise ManualError(f"{chapter}: missing picture {target!r}")
        self.used_images.add(path.name)
        data = base64.b64encode(path.read_bytes()).decode()
        return (f'<figure><img alt="{alt}" src="data:image/png;base64,{data}">'
                f"<figcaption>{alt}</figcaption></figure>")

    def inline(self, text, chapter):
        codes = []

        def keep_code(match):
            codes.append(f"<code>{match.group(1)}</code>")
            return f"\x00{len(codes) - 1}\x00"

        text = html.escape(text, quote=False)
        text = re.sub(r"`([^`]+)`", keep_code, text)
        text = LINK.sub(
            lambda m: f'<a href="{html.escape(self.href(m.group(2), chapter))}">{m.group(1)}</a>',
            text,
        )
        text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
        text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
        return re.sub("\x00(\\d+)\x00", lambda m: codes[int(m.group(1))], text)

    # Blocks ----------------------------------------------------------------------------
    def list_html(self, items, chapter):
        """items: (indent, marker, text) tuples, continuation text already joined."""
        out, index = [], 0
        tag = "ol" if items[0][1][0].isdigit() else "ul"
        base = items[0][0]
        out.append(f"<{tag}>")
        while index < len(items):
            indent, _, text = items[index]
            if indent != base:
                raise ManualError(f"{chapter}: inconsistent list indentation near {text[:40]!r}")
            index += 1
            nested = []
            while index < len(items) and items[index][0] > base:
                nested.append(items[index])
                index += 1
            body = self.inline(text, chapter)
            if nested:
                body += self.list_html(nested, chapter)
            out.append(f"<li>{body}</li>")
        out.append(f"</{tag}>")
        return "".join(out)

    def table_html(self, rows, chapter):
        cells = [[c.strip() for c in row.strip().strip("|").split("|")] for row in rows]
        head, body = cells[0], cells[2:]
        out = ["<table><thead><tr>"]
        out += [f"<th>{self.inline(c, chapter)}</th>" for c in head]
        out.append("</tr></thead><tbody>")
        for row in body:
            out.append("<tr>" + "".join(f"<td>{self.inline(c, chapter)}</td>" for c in row)
                       + "</tr>")
        out.append("</tbody></table>")
        return "".join(out)

    def chapter_html(self, chapter):
        lines = self.texts[chapter].splitlines()
        out, i = [], 0
        while i < len(lines):
            line = lines[i]
            if not line.strip():
                i += 1
            elif line.startswith("```"):
                end = lines.index("```", i + 1)
                code = html.escape("\n".join(lines[i + 1:end]), quote=False)
                out.append(f"<pre><code>{code}</code></pre>")
                i = end + 1
            elif heading := HEADING.match(line):
                level, text = len(heading.group(1)), heading.group(2)
                anchor = "top" if chapter == "README.md" and level == 1 else slug(text)
                out.append(f'<h{level} id="{anchor}">{self.inline(text, chapter)}</h{level}>')
                i += 1
            elif line.startswith("|"):
                rows = []
                while i < len(lines) and lines[i].startswith("|"):
                    rows.append(lines[i])
                    i += 1
                out.append(self.table_html(rows, chapter))
            elif LIST_ITEM.match(line):
                items = []
                while i < len(lines) and lines[i].strip():
                    match = LIST_ITEM.match(lines[i])
                    if match:
                        items.append([len(match.group(1)), match.group(2), match.group(3)])
                    else:
                        items[-1][2] += " " + lines[i].strip()
                    i += 1
                out.append(self.list_html(items, chapter))
            elif (image := IMAGE.fullmatch(line.strip())):
                out.append(self.image(image.group(1), image.group(2), chapter))
                i += 1
            else:
                paragraph = []
                while (i < len(lines) and lines[i].strip() and not lines[i].startswith(("```", "|"))
                       and not HEADING.match(lines[i]) and not LIST_ITEM.match(lines[i])):
                    paragraph.append(lines[i].strip())
                    i += 1
                out.append(f"<p>{self.inline(' '.join(paragraph), chapter)}</p>")
        return "\n".join(out)

    def build(self):
        title_line = next(line for line in self.texts["README.md"].splitlines()
                          if line.startswith("Software v"))
        sections = [f'<section class="chapter">{self.chapter_html(name)}</section>'
                    for name in CHAPTERS]
        unused = sorted({p.name for p in (self.source / "images").glob("*.png")}
                        - self.used_images)
        if unused:
            raise ManualError(f"pictures not used in any chapter: {', '.join(unused)}")
        return TEMPLATE.format(title=f"Soil MIR Studio User Manual · {title_line}",
                               body="\n".join(sections))


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ --text:#20312B; --muted:#52645B; --accent:#28654C; --bg:#F3F6F4; --panel:#FFFFFF;
  --line:#D6E2DA; --code:#EAF0EC; }}
@media (prefers-color-scheme: dark) {{
  :root {{ --text:#E4ECE8; --muted:#A9BDB1; --accent:#9BD2B2; --bg:#121A17; --panel:#17211D;
    --line:#33473D; --code:#1C2824; }}
}}
body {{ margin:0; background:var(--bg); color:var(--text);
  font:16px/1.6 "Avenir Next","Segoe UI",system-ui,sans-serif; }}
main {{ max-width:900px; margin:0 auto; padding:24px 28px 80px; }}
.chapter {{ background:var(--panel); border:1px solid var(--line); border-radius:10px;
  padding:8px 32px 24px; margin:24px 0; }}
h1 {{ font-size:2rem; margin:24px 0 8px; }}
h2 {{ font-size:1.35rem; margin:32px 0 8px; padding-top:8px; border-top:1px solid var(--line); }}
h1 + h2, h1 + p + h2 {{ border-top:none; }}
a {{ color:var(--accent); }}
code {{ background:var(--code); border-radius:4px; padding:1px 5px; font-size:.9em; }}
pre {{ background:var(--code); border-radius:8px; padding:12px 16px; overflow-x:auto; }}
pre code {{ padding:0; background:none; }}
table {{ border-collapse:collapse; width:100%; margin:12px 0; font-size:.95em; }}
th, td {{ border:1px solid var(--line); padding:6px 10px; text-align:left; vertical-align:top; }}
th {{ color:var(--muted); background:var(--code); }}
figure {{ margin:16px 0; }}
figure img {{ max-width:100%; border:1px solid var(--line); border-radius:8px; }}
figcaption {{ color:var(--muted); font-size:.9em; }}
@media print {{ body {{ background:#fff; color:#000; }} .chapter {{ border:none; padding:0;
  break-before:page; }} a {{ color:#000; }} }}
</style>
</head>
<body><main>
{body}
</main></body>
</html>
"""


def software_version(source=SOURCE):
    """The app version the manual describes, from its 'Software vX.Y.Z' line."""
    match = re.search(r"^Software v(\S+) ·", (source / "README.md").read_text(encoding="utf-8"),
                      re.MULTILINE)
    if not match:
        raise ManualError("README.md: missing the 'Software vX.Y.Z · Manual revision N' line")
    return match.group(1)


def write(output=BUILT):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(Manual().build(), encoding="utf-8")
    return output


def manual_file():
    """The manual to show: the bundled copy, or in a source checkout an up-to-date build."""
    if BUNDLED.is_file():
        return BUNDLED
    sources = [SOURCE / name for name in CHAPTERS] + list((SOURCE / "images").glob("*.png"))
    if not BUILT.is_file() or BUILT.stat().st_mtime < max(p.stat().st_mtime for p in sources):
        write(BUILT)
    return BUILT


class _ManualHandler(BaseHTTPRequestHandler):
    """Serve the manual, and nothing else, to this computer's browser."""

    def do_GET(self):
        if self.path.split("?")[0] != "/" + FILE_NAME:
            self.send_error(404)
            return
        body = manual_file().read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


_server = None
_server_lock = threading.Lock()


def manual_url():
    """Address of the manual on a small server only this computer can reach.

    Browsers refuse to load a file from disk when another page asks for it (Safari also when a
    local file forwards to it), so Help serves the manual over http like the app itself.
    """
    global _server
    with _server_lock:
        if _server is None:
            _server = ThreadingHTTPServer(("127.0.0.1", 0), _ManualHandler)
            threading.Thread(target=_server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{_server.server_port}/{FILE_NAME}"


def open_manual(page="home"):
    """Open the manual in a browser tab at the chapter for a sidebar page."""
    manual_file()  # Build or find it first, so a problem is reported here.
    target = manual_url() + "#" + PAGE_CHAPTERS.get(page, "top")
    if not webbrowser.open_new_tab(target):
        raise RuntimeError(f"Could not open a web browser. Open {target} in your browser.")
    return target
