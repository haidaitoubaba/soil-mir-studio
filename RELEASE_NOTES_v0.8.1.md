# Soil MIR Studio v0.8.1

This version adds a User Manual. Nothing changes a computed result.

## User Manual

- Each download now contains `User_Manual.html`. Double-click it to read the manual in your browser, even without internet and even if the app does not start. It covers installation on Windows and macOS, every page of the app, what the QC verdicts and validation metrics mean, and what to do when something goes wrong.
- **Help** at the bottom of the sidebar opens the manual at the chapter for the page you are on. Your work in the app is not interrupted.
- An `example-data` folder with synthetic spectra and reference values (not real soil data) comes with the manual. Its worked example takes about 20 minutes: check repeat scans, build a model, predict new soils and find your work again.
- The manual is also on the [project page](https://github.com/haidaitoubaba/soil-mir-studio/tree/v0.8.1/docs/user-manual).

## Other changes

- README lists the real names of the files each run writes, and describes the six-sheet prediction workbook.

## Verification

The full automated suite passed 757 tests; one optional test, which needs local PerkinElmer spectra, was skipped. Both downloads were checked to contain the manual and the example data.

## Downloads

Download the Windows ZIP or the macOS TAR.GZ and extract it into a folder you can write to. On Windows, open `run_app.bat`. On macOS, open `run_app.command`. Both need Python 3.11 or newer and an internet connection the first time they start, to install what they need. `SHA256SUMS.txt` lists the checksums of the downloads.
