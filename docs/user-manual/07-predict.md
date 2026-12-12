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
   spaced and cover the model's range.
2. Enter the **Prediction results directory**. With a project open, the default is the project's
   `predictions` folder and workbooks go straight into it. If you choose another directory, the app
   creates a `predictions` folder inside it. **Results** shows where the workbook was saved.
3. Click **Check only** to test compatibility, or **Run prediction** to predict.

## 7.3 Spectral Compatibility

The new spectra must cover the wavenumbers the model was built on. **Spectral compatibility** reports
the result, for example **Full coverage**, and **Spectral coverage details** lists each scan.

- Models built with the optimized (General A) procedure (v0.8.0 and later) need the new spectra to span the
  model's whole spectral grid. The point spacing may differ; the app resamples it.
- Older (legacy) models may extend the new spectra a little at the ends of the range, up to a limit
  (10 cm⁻¹ by default). Above 0.25 cm⁻¹ the app asks you to tick **Confirm calculated endpoint
  extrapolation** before predicting; check the effect on the predictions. Larger gaps are refused.
- **Change settings → Crop input spectra** limits the new spectra to a range before they are aligned
  to the model. Leave a bound blank to keep that end. At least two measured points must remain.
  Click **Check only** again after cropping.
- **Change settings → OPUS wavenumber axis** is **Match saved model**; leave it there. It uses the way
  the model's own OPUS files were read. The other choices are for diagnosing old models only.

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
Coverage* and *Wavenumber Grid*. **Open results folder** opens the folder.

If you change the inputs after a run, the old result stays visible with the note *Historical result —
not a prediction for the current input settings* until you run the prediction again.
