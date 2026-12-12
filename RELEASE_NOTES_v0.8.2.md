# Soil MIR Studio v0.8.2

This version fixes **Help** in Safari. Nothing changes a computed result.

## Fixes

- In v0.8.1, clicking **Help** in Safari showed "Safari Can't Open the Page", because Safari does not let one file on your computer open another. Help now opens the manual through the app itself, at the chapter for the page you are on. It uses the same kind of local web address as the app itself, so any browser that shows the app can show the manual.
- If Help ever does not open, double-click `User_Manual.html` in the app folder. It works without the app and without internet.

## Verification

The full automated suite passed 757 tests; one optional test, which needs local PerkinElmer spectra, was skipped. On macOS, clicking **Help** on the Predict page opened the manual at the Predict chapter in Safari.

## Downloads

Download the Windows ZIP or the macOS TAR.GZ and extract it into a folder you can write to. On Windows, open `run_app.bat`. On macOS, open `run_app.command`. Both need Python 3.11 or newer and an internet connection the first time they start, to install what they need. `SHA256SUMS.txt` lists the checksums of the downloads.
