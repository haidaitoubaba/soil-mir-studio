## Fixed Model Comparison

Open Modeling → Train → Fixed Model Comparison to compare paired spectral datasets. Use a common wavenumber grid, interval and preprocessing, then inspect leave-one-soil-out errors by PLS rank. The comparison averages replicate spectra by soil and reports predictions in reference units. Export the comparison workbook to retain the results. This workflow does not save fitted models or add entries to Run History.

## Documentation and verification

Updated Start Here, Modeling and Run History, including a synthetic screenshot. Verified offline HTML images and navigation, six Help destinations and manual packaging. All 777 tests passed on macOS. Coverage includes paired inputs, the comparison workflow and release packaging. Cross-setting tests now allow small platform-dependent floating-point differences for spectral angles, their ratio and mean differences. Reference fixtures and existing numerical algorithms are unchanged.

The Windows archive was checked on macOS. Native Windows execution was not tested.
