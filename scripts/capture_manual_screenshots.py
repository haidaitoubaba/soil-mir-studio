"""Retake the User Manual screenshots from the running app and the synthetic example data.

Run on macOS from the repository root with a Python that has Playwright installed
(pip install playwright); it drives the installed Google Chrome, so no browser download is
needed. The app runs from this checkout's .venv with a throwaway home folder, so no recent
projects, paths or research data from this computer appear in the pictures.

    python scripts/capture_manual_screenshots.py
"""
from __future__ import annotations

import os
import sys
import re
import tempfile
import socket
import subprocess
import time
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "docs" / "user-manual" / "images"
DEMO_HOME: Path
DATA: Path
VIEWPORT = {"width": 1280, "height": 860}
TIMEOUT = 120_000


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def prepare_home():
    (DEMO_HOME / "Documents").mkdir(parents=True)
    subprocess.run(
        [str(ROOT / ".venv" / "bin" / "python"),
         str(ROOT / "scripts" / "make_manual_example.py"), str(DATA)],
        check=True, capture_output=True,
    )
    (DATA / "Results" / "predictions").mkdir(parents=True)


def start_app(port):
    python = ROOT / ".venv" / "bin" / "python"
    env = {**os.environ, "HOME": str(DEMO_HOME)}
    process = subprocess.Popen(
        [str(python), "-m", "streamlit", "run", "app/Home.py", "--server.headless=true",
         "--server.address=127.0.0.1", f"--server.port={port}",
         "--browser.gatherUsageStats=false"],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
    )
    for _ in range(120):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            return process
        except OSError:
            time.sleep(0.5)
    process.terminate()
    raise RuntimeError("The app did not start.")


def idle(page: Page):
    """Wait until Streamlit has finished rerunning the page."""
    page.wait_for_timeout(600)
    expect(page.get_by_test_id("stStatusWidget")).to_have_count(0, timeout=TIMEOUT)
    page.wait_for_timeout(600)


def shot(page: Page, name, *, full=False):
    page.mouse.move(VIEWPORT["width"] - 10, VIEWPORT["height"] // 2)
    idle(page)
    page.screenshot(path=IMAGES / f"{name}.png", full_page=full)
    print("saved", name)


def fill(page: Page, label, value):
    box = page.get_by_label(label, exact=True)
    box.fill(value)
    box.press("Enter")
    idle(page)


def click(page: Page, name, *, nth=0):
    """Click a button by its label; step tiles also carry an icon name before the label."""
    pattern = re.compile(rf"(^|\s){re.escape(name)}$")
    page.get_by_role("button", name=pattern).nth(nth).click()
    idle(page)


def scroll_to(page: Page, text):
    """Scroll so that the heading with this text sits near the top of the window."""
    page.get_by_text(text, exact=True).first.evaluate(
        "node => node.scrollIntoView({block: 'start'})"
    )
    page.wait_for_timeout(600)


def capture_fixed(page, base):
    import shutil

    parent = DATA / "Paired instruments"
    for label in ["Instrument A", "Instrument B"]:
        group = parent / label
        shutil.copytree(DATA / "calibration_spectra", group / "Spectra")
        shutil.copyfile(DATA / "calibration_reference.xlsx", group / "Reference.xlsx")
    page.goto(f"{base}/Modeling")
    idle(page)
    click(page, "Train")
    page.get_by_text("Fixed Model Comparison", exact=True).first.click()
    idle(page)
    fill(page, "Paired modeling folder", str(parent))
    shot(page, "modeling-fixed")
    click(page, "Run fixed LOSO")
    page.get_by_text("Download comparison workbook", exact=True).first.wait_for(timeout=20000)


def capture(page: Page, base):
    if "--fixed" in sys.argv:
        capture_fixed(page, base)
        return
    page.goto(base)
    idle(page)
    page.get_by_text("New or open a project").click()
    idle(page)
    shot(page, "home")

    # Spectral QC
    page.goto(f"{base}/Spectral_QC")
    idle(page)
    fill(page, "Spectra folder or CSV/.dpt file", str(DATA / "calibration_spectra"))
    shot(page, "qc-setup")
    click(page, "Run QC")
    page.get_by_role("button", name="Fail · 1").click()
    idle(page)
    shot(page, "qc-samples")

    # Cleanup: create a session in the embedded workbench and show the PCA review
    page.goto(f"{base}/Cleanup")
    idle(page)
    workbench = page  # the workbench is a Streamlit component in the page itself
    workbench.get_by_role("button", name="New session…").last.click()
    workbench.locator("#new-workbook").fill(str(DATA / "calibration_reference.xlsx"))
    workbench.locator("#new-spectra").fill(str(DATA / "calibration_spectra"))
    workbench.locator("#new-output").fill(str(DATA / "Cleanup"))
    (DATA / "Cleanup").mkdir(exist_ok=True)
    workbench.locator("#new-inspect").click()
    expect(workbench.locator("#new-select-all")).to_be_enabled(timeout=TIMEOUT)
    workbench.locator("#new-select-all").click()
    expect(workbench.locator("#new-create")).to_be_enabled(timeout=TIMEOUT)
    shot(page, "cleanup-new-session")
    workbench.locator("#new-create").click()
    workbench.get_by_text("PCA review", exact=True).first.wait_for(timeout=TIMEOUT)
    page.wait_for_timeout(4000)
    shot(page, "cleanup-pca")

    # Modeling
    page.goto(f"{base}/Modeling")
    idle(page)
    fill(page, "Spectra folder or CSV/.dpt file", str(DATA / "calibration_spectra"))
    fill(page, "Reference workbook", str(DATA / "calibration_reference.xlsx"))
    fill(page, "Results directory", str(DATA / "Results"))
    shot(page, "modeling-data")
    click(page, "Check data")
    click(page, "Select all", nth=0)
    click(page, "Select all", nth=1)
    shot(page, "modeling-properties")
    click(page, "Next: Validation")
    methods = page.get_by_role("combobox", name="Validation methods")
    methods.click()
    methods.fill("K-fold")
    methods.press("Enter")
    methods.press("Escape")
    idle(page)
    click(page, "Next: Train")
    click(page, "Check only")
    page.get_by_text("Check details", exact=True).click()
    idle(page)
    shot(page, "modeling-train-check")
    click(page, "Check and train")
    if page.get_by_role("button", name="Continue training", exact=True).count():
        click(page, "Continue training")
    page.get_by_text("Overview", exact=True).first.wait_for(timeout=TIMEOUT * 3)
    idle(page)
    shot(page, "modeling-results")
    click(page, "Diagnostics")
    click(page, "Rank & splits")
    scroll_to(page, "Choosing the rank")
    shot(page, "modeling-rank")
    click(page, "Export")
    click(page, "Use original final model in Predict")

    # Predict
    page.goto(f"{base}/Predict")
    idle(page)
    fill(page, "Model library / Results directory", str(DATA / "Results"))
    page.get_by_role("combobox", name="Saved model").click()
    page.get_by_role("option").filter(has_text="SOC").first.click()
    idle(page)
    click(page, "Preview selected model")
    click(page, "Use selected saved model")
    fill(page, "External spectra folder or CSV/.dpt file", str(DATA / "external_spectra"))
    fill(page, "Reference workbook", str(DATA / "external_reference.xlsx"))
    sheet = page.get_by_role("combobox", name="Reference sheet")
    sheet.click()
    page.get_by_role("option", name="SOC").click()
    idle(page)
    fill(page, "Prediction results directory", str(DATA / "Results"))
    click(page, "Check only")
    scroll_to(page, "Spectral compatibility")
    page.get_by_text("Spectral coverage details", exact=True).first.click()
    shot(page, "predict-input")
    click(page, "Run prediction")
    page.get_by_text("Prediction complete.").wait_for(timeout=TIMEOUT)
    click(page, "Validation")
    shot(page, "predict-results")

    # Run History
    page.goto(f"{base}/Run_History")
    idle(page)
    fill(page, "Results directory", str(DATA / "Results"))
    shot(page, "history-library")


def main():
    with tempfile.TemporaryDirectory(prefix="studio-manual-") as work:
        capture_demo(Path(work) / "demo")


def capture_demo(home):
    global DEMO_HOME, DATA
    DEMO_HOME = home
    DATA = home / "Documents" / "Example data"
    IMAGES.mkdir(parents=True, exist_ok=True)
    prepare_home()
    port = free_port()
    process = start_app(port)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome")
            context = browser.new_context(
                viewport=VIEWPORT, device_scale_factor=2, color_scheme="light",
            )
            page = context.new_page()
            page.set_default_timeout(TIMEOUT)
            capture(page, f"http://127.0.0.1:{port}")
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=30)


if __name__ == "__main__":
    main()
