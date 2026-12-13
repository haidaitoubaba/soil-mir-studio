# Soil MIR Studio v0.8.3

## Use saved models across instruments

Predict can now use an existing optimized Bruker model with PerkinElmer `.sp` scans that lack unused endpoints. Open the original model, leave cropping off and select **Check only**. The app checks the channels used by the model, including points needed for smoothing and derivatives. It resamples different point spacings without extrapolating optimized models. If required data are missing, the coverage report identifies the file and interval.

A successful coverage check means the model can run. Use independent soils with measured values to evaluate prediction accuracy on another instrument.

## Changes to new calibrations

New fits use measured points within the requested bounds, defaulting to 600–4000 cm⁻¹, before smoothing or differentiation. Mixed Bruker and PerkinElmer fits use a shared grid based on Bruker spacing. Check the working range, spacing and limiting files in preflight.

New fits can produce different selected regions, ranks and predictions. Existing models keep their saved preprocessing behavior. Use v0.8.3 for models trained with the new grid policy. Finish older incomplete runs in their original app version.

## User Manual and downloads

The updated manual explains mixed inputs, working grids, prediction checks and troubleshooting. Open **Help** in the app or download the standalone HTML. Both archives include the same offline manual and synthetic example data.

Extract the macOS TAR.GZ or Windows ZIP to a writable folder. Start `run_app.command` on macOS or `run_app.bat` on Windows. Python 3.11 or newer and internet access are needed for the first setup. SHA256SUMS.txt covers both archives and the standalone manual.
