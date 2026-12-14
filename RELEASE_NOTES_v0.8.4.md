# Soil MIR Studio v0.8.4

## Fewer unnecessary training prompts

Modeling preflight now accepts a shortfall of up to two sampling intervals at either end of each scan. Each instrument keeps its own spacing for this check. With a spacing of 1.426 cm⁻¹, a scan ending at 3998.022 cm⁻¹ no longer triggers a warning for a requested upper limit of 4000 cm⁻¹.

Larger gaps still prompt a review. Check details continues to show the actual working grid, which may be narrower after alignment. This update leaves training data, model calculations and saved-model prediction checks unchanged.

## User Manual

The Modeling and Troubleshooting chapters explain the threshold and how to review mixed inputs. Both archives include the offline manual. You can also open Help in the app or download the HTML separately.

Extract the macOS TAR.GZ or Windows ZIP to a writable folder and start run_app.command or run_app.bat. First setup requires Python 3.11 or newer and internet access. SHA256SUMS.txt covers both archives and the standalone manual.
