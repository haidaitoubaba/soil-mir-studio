# Soil MIR Studio v0.7.2

Spectral QC can now compare scans of the same sample measured with different settings, not only Bruker against PerkinElmer.

## Compare settings

- A setting is the instrument (Bruker OPUS `.0`, PerkinElmer `.sp` or CSV) plus an optional tag in the file name. For example, `NSDA-1030-noCO2_1.sp` and `NSDA-1030_noCO2_1.sp` are scans of NSDA-1030 measured with the setting "PerkinElmer · noCO2". OPUS names such as `NSDA-1030_well_1_D4.0` and USDA names such as `25333noCO2XS01.0` work the same way. You do not need to rename files.
- A tag is recognized only when the name without it is also a sample in the same folder. `NSDA-1030` is never split into `NSDA` and `1030`, and pure numbers such as `253331` are never split.
- Setup lists the tags it found with the number of files. Untick a tag if it is really part of the sample name.
- A Custom filename rule can mark the tag itself with `{setting}`, for example `{sample}-{setting}_{rep}`, or with a `setting` group in a regular expression. Files without the tag still match.
- Information stored in the files (atmospheric correction, wavenumber spacing) never creates a setting. Spectral QC warns when it differs within one setting, for example a `-noCO2` file that records atmospheric correction on.

## Diagnostics and report

- The Cross-instrument comparison is now the Cross-setting comparison. Each pair of settings is compared on its own: three settings give three pairs per sample. A setting list shows how many samples and scans each setting has, and you can choose which pairs of settings the tables show.
- Each pair of settings uses the wavenumber range its own scans share, so adding a setting does not change the results of the other pairs. A folder with only Bruker and PerkinElmer scans gives the same values as v0.7.1.
- A setting with a single scan of a sample has no repeat-scan value; that cell is empty and the ratio uses the other setting's repeat scans, or the batch median of that pair of settings when neither has any.
- The overlay plot shows one colour per setting, and you can choose which settings it shows. The difference plot shows the mean of any setting A minus the mean of any setting B.
- **Compare all preprocessing methods** now also shows how each sample changes across the preprocessing methods, not only the median over all samples. Choose a metric to see one row per sample and one column per method; the last row is the median and equals the method table above. The cross ÷ replicate ratio sits next to that sample's replicate Pearson r: a low ratio means the settings agree only while repeat scans still agree. A chart shows one point per sample for each method, with a chosen sample drawn as a line. The Sample inspector lists the selected sample's values for every method. Export the table as CSV; the Excel report has it in the new sheet **Cross-setting methods by sample**. The method medians are unchanged.
- In the Excel report, the cross-setting sheets have Setting A and Setting B columns, and a new Setting list sheet lists the settings.
- Expected replicates are filled in for each setting. In a folder with more than one setting, Calibration asks which setting to use.

## Verification

The full automated suite passed 619 tests. One optional test that needs local PerkinElmer spectra was skipped. A Bruker and PerkinElmer folder gives exactly the same values as v0.7.1 in every QC and cross-setting table, checked against values saved from v0.7.1 and on the Costa Rica test folder (244 files). With the 97 `-noCO2` files added (341 files), Spectral QC finds 49 samples, 3 settings and 3 pairs of settings for every sample, and the Bruker–PerkinElmer values stay unchanged. New tests cover tag recognition (dash, underscore, USDA names, unticked tags, Custom rules with `{setting}`), every pair of settings, a setting with a single scan, a fourth setting, warnings within one setting and calibration with one setting.

## Downloads

Download the Windows ZIP or macOS TAR.GZ and extract it into a writable folder. On Windows, open `run_app.bat`. On macOS, open `run_app.command`. The distributions require Python 3.11 or newer and internet access on first launch to install dependencies. `SHA256SUMS.txt` contains the archive checksums.
