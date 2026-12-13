# 3. Prepare Your Spectra and Reference Workbook

Spectral QC, Cleanup, Modeling and Predict accept the same file formats. Modeling needs a
reference workbook. Predict needs one only for external validation. For optimized models, each
scan must be evenly spaced and cover the [required inputs](07-predict.md#73-spectral-compatibility).
Different instruments can have different point spacing.

## 3.1 Supported Spectra

A spectra source is either a **folder** or a **single CSV or `.dpt` file**.

| Format | Typical file name | What one file holds |
| --- | --- | --- |
| Bruker OPUS | `NSDA-1030_1_D4.0` (extension `.0`, `.1`, `.2`, …) | One scan |
| PerkinElmer | `NSDA-1030_1.sp` | One scan |
| Two-column CSV or OPUS `.dpt` | `SOIL-001_1.csv` | One scan: wavenumber and absorbance |
| CSV long table | `scans.csv` | Many scans, one row per scan and wavenumber |
| CSV wide table | a Spectral QC export | Many scans, one row or one column per scan |

Rules for every format:

- Spectra must be **mid-infrared absorbance** with the x-axis in **wavenumbers (cm⁻¹)**. Axes may run
  from high to low or from low to high. The app checks only that the numbers look plausible (the
  lowest below 100 is refused, and the highest must lie between 2500 and 8000), so confirm the units
  in your instrument export. A spectrum cropped to, say, 600–1800 cm⁻¹ is refused by this check.
- Only files directly inside the folder are read; subfolders are ignored, and so are hidden files.
- PerkinElmer `.sp` files must hold absorbance in cm⁻¹, as exported by Spectrum Two.

**Using two instruments.** To train a mixed model, put the Bruker OPUS and PerkinElmer `.sp`
files in one folder. In **Modeling → Data**, select that folder and a workbook listing the
scans to include. Give each scan its own row and exact file name. Use the same `Sample` and
reference value for all scans of one physical soil. Keep all scans of any independent test
soil out of training, including scans from the other instrument.

Check instrument assignments in **Spectral QC → Grouping preview**. A frozen QC selection
contains one setting. To train on more than one, use the folder and a workbook listing only
reviewed scans. Leave the frozen selection blank. For prediction with an existing model,
only the new scans are needed. No CSV conversion is required.

## 3.2 Spectra Table Layouts

**Two-column file (CSV or `.dpt`).** One scan per file. A header row is optional:

```
wavenumber_cm_1,absorbance
4000.0,0.4213
3996.0,0.4220
...
```

Without a header that names cm⁻¹, the file needs at least 50 consecutive wavenumbers so the app can
recognise the axis.

**Long table.** Many scans in one CSV, one row per scan and wavenumber:

```
spectrum_id,wavenumber_cm_1,absorbance
SOIL-001_1,4000.0,0.4213
SOIL-001_1,3996.0,0.4220
...
SOIL-001_2,4000.0,0.4198
```

Each distinct `spectrum_id` is one scan. Optional columns `sample_id`, `source_replicate`,
`measurement_position` and `laboratory` are used for QC grouping. If the table holds more than one
laboratory, Spectral QC asks which one to check.

**Wide table.** One row (or one column) per scan, with the wavenumbers as the other dimension. This
is the layout Spectral QC writes when you export spectra as a **CSV table**, so an exported table can
be read back anywhere in the app. Each scan needs a unique `File Name`, `spectrum_id`, `scan_id` or
`Sample ID`. Optional `Sample ID`, `Replicate ID` and `Setting` columns keep the original grouping.
Empty cells are skipped for that scan. A wide table needs at least 50 consecutive wavenumbers.

## 3.3 Samples, Replicates, Wells and Settings

Spectral QC needs to know which scans belong to the same soil. It reads this from the file name:

- **Sample**: the soil, for example `SOIL-001` or `NSDA-1030`.
- **Replicate**: the repeat number, for example `_1`, `_2`. Use numbers.
- **Well** (optional): a position on a sample plate.
- **Setting**: how the scan was measured. A `Setting` column in a spectra table is used when present.
  Otherwise the setting comes from the file type (Bruker OPUS, PerkinElmer `.sp`, or CSV and `.dpt`
  together) and from tags in the file name, such as `noCO2` or `well`. A folder that mixes untagged
  OPUS and CSV files is not always split into settings.

For example, `NSDA-1030_1.sp` and `NSDA-1030_2.sp` are two replicates of sample NSDA-1030, and
`NSDA-1030-noCO2_1.sp` is a scan of the same sample with the setting tag `noCO2`. A tag is recognised
only when the name without it is also a sample in the same folder, so a name like `NSDA-1030` is
never split by accident.

Replicates are compared only within the same setting. Scans of one sample measured with different
settings are compared separately in **Spectral QC → Compare → Cross-setting**.

The automatic rule recognises common naming styles such as `471-H1-1.0`, `25333XS01.0` and
`SOIL-001_1.csv`. If your names follow a different pattern, or you need a fixed list, see
[Spectral QC Setup](04-spectral-qc.md#41-setup-choose-and-group-the-scans).

## 3.4 The Reference Workbook

The reference workbook is an Excel file (`.xlsx`) with the measured laboratory values. Put **one
worksheet per property**, named after the property (for example `SOC`, `Clay`, `pH`). Each property
sheet needs these columns, spelled exactly like this:

| Column | Required | Meaning |
| --- | --- | --- |
| `Sample` | Yes | The soil sample ID. Several scans of one soil share the same Sample. |
| `File Name` | Yes | The exact spectrum file name, including the extension (for example `SOIL-001_1.csv`). |
| `Reference Value` | Yes | The measured value. Must be a number. Modeling skips rows left empty. |
| `Group` | For LOGO and Cleanup | A site, field, treatment or batch. Needed for Leave-One-Group-Out validation and for Cleanup; can also help balance K-fold and Monte Carlo splits. |

Write one row per scan, so a soil scanned twice appears in two rows with the same `Sample` and
`Reference Value`:

| Sample | File Name | Group | Reference Value |
| --- | --- | --- | --- |
| SOIL-001 | SOIL-001_1.csv | North | 23.4 |
| SOIL-001 | SOIL-001_2.csv | North | 23.4 |
| SOIL-002 | SOIL-002_1.csv | South | 11.0 |

For a table source, `File Name` can be the scan ID shown in the preview. If the same ID appears in
two tables, use the full key the app shows, such as `scans.csv::25333XS01.0`.

**Property Metadata sheet.** Add a sheet named `Property Metadata` to record units and a
transformation for each property. Modeling can do without it; [Cleanup](05-cleanup.md) requires it,
with complete rows (every scan with a value and a Group) in each property sheet:

| Property | Units | Transform | Exclude CO2 |
| --- | --- | --- | --- |
| SOC | g/kg | none | Yes |
| Clay | g/kg | none | Yes |

- **Transform** is applied to the reference values before modelling and reversed for the results, so
  enter the values on their original scale. Allowed values: `none`, `sqrt`, `log`, `log10`, `cbrt`,
  `boxcox`, `yeojohnson`. `log` means ln(1 + value) and `log10` means log₁₀(1 + value); these and
  `sqrt` need values of zero or more. `boxcox` needs values above zero. For `boxcox` and
  `yeojohnson` the parameter is estimated from the training values in each split.
- **Exclude CO2** (`Yes` or `No`) removes the atmospheric CO₂ band (2300–2400 cm⁻¹) for that
  property. Leave it empty to use the setting chosen in Modeling (in Cleanup, empty means No).

Sheets named `Property Metadata`, `Lookup table` and `Transformation` are never read as properties.
The example `calibration_reference.xlsx` follows this layout.
