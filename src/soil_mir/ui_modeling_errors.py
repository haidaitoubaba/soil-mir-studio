"""Actionable Modeling errors and collapsed diagnostics for unexpected failures."""
from csv import Error as CsvError
from tempfile import TemporaryFile
from traceback import format_exception

import streamlit as st

from soil_mir.config import ColumnConfig
from soil_mir.io.reference import ReferenceDataError


_COLUMNS = ColumnConfig()
REFERENCE_LAYOUT = (
    f"Use one worksheet per property with the headers **{_COLUMNS.sample_id}**, "
    f"**{_COLUMNS.reference_file}**, and **{_COLUMNS.reference_value}**."
)


def check_results_folder(path):
    path.mkdir(parents=True, exist_ok=True)
    with TemporaryFile(dir=path):
        pass


def show_modeling_error(exc, summary, *, source=None):
    if isinstance(exc, ReferenceDataError):
        message = f"{str(exc).rstrip('.')}. {REFERENCE_LAYOUT}"
    elif source == "reference" and isinstance(exc, (FileNotFoundError, IsADirectoryError)):
        message = f"The reference workbook was not found. Choose an Excel file. {REFERENCE_LAYOUT}"
    elif source == "reference" and isinstance(exc, OSError):
        message = (
            "The reference workbook could not be read. Choose an accessible Excel file. "
            + REFERENCE_LAYOUT
        )
    elif source == "spectra" and isinstance(exc, (FileNotFoundError, NotADirectoryError)):
        message = "The spectra folder or a scan was not found. Choose the folder containing your spectra."
    elif source == "spectra" and isinstance(exc, OSError):
        message = "The spectra could not be read. Choose a folder you can open and check that the scans are available."
    elif source == "spectra" and isinstance(exc, (ValueError, CsvError)):
        message = (f"{str(exc).rstrip('.')}. Choose readable OPUS or PerkinElmer scans, "
                   "or CSV files with wavenumber and absorbance columns.")
    elif source == "results" and isinstance(exc, (OSError, ValueError)):
        message = "Results could not be written to this folder. Choose a results folder you can write to."
    elif source == "profile" and isinstance(exc, OSError):
        message = "The profile could not be read. Choose an accessible profile in the results folder."
    elif source == "profile" and isinstance(exc, ValueError):
        message = "This profile has an invalid format or settings. Choose another saved profile."
    elif source == "qc" and isinstance(exc, (OSError, ValueError, KeyError, TypeError)):
        message = "The QC selection could not be used. In Data, choose a frozen QC file for this spectra folder."
    elif source == "resume" and isinstance(exc, (OSError, ValueError, KeyError, TypeError)):
        message = f"The saved run could not be resumed. {exc}"
    elif source == "preflight" and isinstance(exc, ValueError):
        message = f"{str(exc).rstrip('.')}. Review your data and training settings, then check again."
    elif source == "preflight" and isinstance(exc, OSError):
        message = "A file could not be read or written. Check your input files and results folder in Data."
    else:
        st.error(summary)
        with st.expander("Technical details"):
            st.code("".join(format_exception(exc)), language="text")
        return
    st.error(message)
