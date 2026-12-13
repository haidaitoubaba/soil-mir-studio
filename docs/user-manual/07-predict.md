# 7. Predict

Predict applies a saved final model to new spectra. With measured values for the new soils, it also
tells you how well the model did on them (external validation). It has three steps: **Model**,
**Input and run** and **Results**.

## 7.1 Model

1. Under **Model source**, choose **Run History** to pick from your saved runs, or **Browse model
   file** to open a `.joblib` model file directly.
2. For **Run History**, enter the **Model library / Results directory** (the results directory used in
   Modeling; **Use current project results** fills it in), then pick a model from **Saved model**.
   Each entry shows the run, property, validation method, preprocessing, rank and R². Type in the list
   to search it.
3. Click **Preview selected model** to see its property, rank, preprocessing, **Model metadata** and
   **Historical validation performance**.
4. Click **Use selected saved model** (or **Use selected model file**). The model is now active.

Only open `.joblib` files you trust, such as models made with this app. A model file can run code when
it is opened.

**Use original final model in Predict** in Modeling, **Use this refit in Predict**, and **Use selected
model in Predict** in Run History open this page with the model already chosen.

## 7.2 Input and Run

![Input and run with the spectral compatibility check](images/predict-input.png)

Choose the **Prediction mode**:

- **Prediction only**: predicts every scan as its own sample (two scans of one soil give two rows).
  No measured values are needed.
- **External validation**: compares the predictions with measured values. Choose the **Reference
  workbook** and the **Reference sheet** for the property. Scans are matched to soils by the exact
  `File Name` → `Sample` mapping in that sheet, and replicate scans of one soil are averaged.
  Metrics are calculated for soils with a measured value. They estimate performance on new soils
  only when these soils were not used to build or clean the model, and when the property and its
  units match the model.

Then:

1. Enter the **External spectra folder or CSV/.dpt file**. Any
   [supported format](03-prepare-your-data.md#31-supported-spectra) works, if its points are evenly
   spaced and provide all the inputs required by the saved model.
2. Enter the **Prediction results directory**. With a project open, the default is the project's
   `predictions` folder and workbooks go straight into it. If you choose another directory, the app
   creates a `predictions` folder inside it. **Results** shows where the workbook was saved.
3. Click **Check only** to test compatibility, or **Run prediction** to predict.

## 7.3 Spectral Compatibility

**Using a Bruker model with PerkinElmer scans.** Load the original `.joblib` in **Model**.
In **Input and run**, select the folder of new `.sp` scans. Leave cropping off and click
**Check only**. Expand **Spectral coverage details**. You can use the original model without
its training files when every scan supplies the required inputs.

| What you see | What to do |
| --- | --- |
| *Full coverage* | The measured range covers the saved grid. Click **Run prediction**. |
| *All required inputs covered* | Only unused endpoints are missing. You can run the saved model directly. |
| *Resampling to the saved grid is required* | The app aligns the scan automatically. This can accompany either successful result. |
| *Insufficient measured coverage or invalid grid* | Check the file and missing interval in the details. Remove any restrictive crop and check again. If required points are still missing, supply a wider scan. The batch stops until the issue is resolved. |

**Which points matter?** For optimized General A models, the check includes the selected
regions and the neighboring points used by the saved smoothing or derivative window. A scan
starting at 450 cm⁻¹ can work with an older model whose grid starts at 399 cm⁻¹ if the missing
end is unused. Conversely, a scan starting at 600 may be too short for an older model whose
first selected point is 600 if a derivative needs lower points. The app checks the saved
recipe for each file. It does not extrapolate optimized models.

**Change settings → Crop input spectra** restricts the measured input before the check.
Keep at least three evenly spaced measured points for optimized models and enough points for
the complete preprocessing window. Click **Check only** again after changing either bound.

Older conventional PLS models retain their original coverage controls. In automatic mode the
default maximum endpoint extrapolation is 10 cm⁻¹. Above 0.25 cm⁻¹, review the effect and tick
**Confirm calculated endpoint extrapolation** to proceed. If **OPUS wavenumber axis** is shown,
leave it at **Match saved model**.

A successful check means the model can calculate a result. To assess accuracy on a new
instrument, choose **External validation** and use independent soils with measured values.

## 7.4 Results

![External validation results for the six new soils](images/predict-results.png)

**Results** has three views:

- **Predictions**: **Sample predictions** (one row per soil) and **Individual spectrum predictions**
  (one row per scan).
- **Validation** (external validation only): the same seven metrics as in Modeling, calculated on the
  new soils, and a measured-against-predicted chart.
- **Model & coverage**: the model used and the spectral coverage of the new scans.

**Download prediction results Excel** saves the workbook (it is also saved automatically in the
`predictions` folder), and **Download sample predictions CSV** saves the sample table. The workbook
has the sheets *Replicate Predictions*, *Sample Predictions*, *Metrics*, *Model Info*, *Spectral
Coverage* and *Wavenumber Grid*. For optimized models, *Model Info* lists `Required intervals (cm⁻¹)`.
*Spectral Coverage* shows the measured range, `Required coverage (%)`, `Interpolation` and
the decision for each file. **Open results folder** opens the folder.

If you change the inputs after a run, the old result stays visible with the note *Historical result —
not a prediction for the current input settings* until you run the prediction again.
