# 1. Start Here

## 1.1 Find Help for Your Task

Soil MIR Studio has six pages, listed in the sidebar on the left of the window:

| Page | Use it to |
| --- | --- |
| **Home** | Open a project and jump to a task. |
| **Spectral QC** | Check that the repeat scans of each soil sample agree, and decide which scans to keep. |
| **Cleanup** | Find spectra and reference values that do not fit the rest, property by property, and record why you exclude any. |
| **Modeling** | Build PLSR models, validate them and save a final model. |
| **Predict** | Apply a saved model to new spectra, with or without measured values to compare. |
| **Run History** | Find, reopen, resume or delete earlier model runs. |

A typical project goes from Spectral QC to Cleanup to Modeling to Predict, but each page also works on
its own. You can, for example, train a model without running Spectral QC first.

Use the sidebar to switch pages; **Home** has shortcuts to the main tasks. Spectral QC, Modeling,
Predict and Run History are split into steps, shown as large buttons across the top, and many steps
have a **Next** button. Cleanup has its own stages, which open in order. Moving between steps never
starts a calculation by itself.

This manual is for v0.8.0. For another version, use the manual for that version: it is in the
`docs/user-manual` folder of the
[project's GitHub page](https://github.com/haidaitoubaba/soil-mir-studio), under that version's tag.

Where to find this manual:

- **In the app folder.** Downloads after v0.8.0 contain `User_Manual.html` and the `example-data`
  folder. Double-click `User_Manual.html` to read it in your browser, even when the app does not
  start.
- **In the app.** In versions after v0.8.0, **Help** at the bottom of the sidebar opens this manual at
  the chapter for the page you are on.
- **For v0.8.0.** Download `soil-mir-studio-v0.8.0-User_Manual.html` from the
  [v0.8.0 release page](https://github.com/haidaitoubaba/soil-mir-studio/releases/tag/v0.8.0).

## 1.2 Install and Launch on Windows

You need Windows 10 or 11, about 1 GB of free disk space and an internet connection the first time you
start the app.

1. **Install Python 3.11 or newer.** Download the Windows installer from
   [python.org/downloads](https://www.python.org/downloads/) and run it. Keep the option that
   installs the `py` launcher selected. Ticking **Add python.exe to PATH** also works.
2. **Download the app.** Open the
   [latest release page](https://github.com/haidaitoubaba/soil-mir-studio/releases/latest) and
   download the file ending in `-windows.zip`, for example `soil-mir-studio-v0.8.0-windows.zip`.
3. **Extract it.** Right-click the ZIP file, choose **Extract All…**, and extract it to a folder you can
   write to, such as `Documents`. Do not run the app from inside the ZIP window, and avoid
   `C:\Program Files`, which ordinary users cannot write to.
4. **Start the app.** Open the extracted folder and double-click `run_app.bat`. A black command window
   opens. If Windows shows **Windows protected your PC**, choose **More info** and then **Run anyway**.

The first start takes several minutes because the launcher downloads the Python packages the app
needs. The command window shows its progress:

```
[1/4] Python 3.12.7: OK
[2/4] Creating local Python environment...
[3/4] Installing or updating Soil MIR Studio dependencies...
      First setup can take several minutes. Please keep this window open.
[4/4] Starting Soil MIR Studio...
      Keep this terminal window open while using the app.
      App URL: http://127.0.0.1:8501
Soil MIR Studio is ready.
Opened Soil MIR Studio in your default browser.
```

The app then opens in your web browser. Later starts skip the installation and take a few seconds.

## 1.3 Install and Launch on macOS

You need macOS, about 1 GB of free disk space and an internet connection the first time you start the
app.

1. **Install Python 3.11 or newer.** Download the macOS installer from
   [python.org/downloads](https://www.python.org/downloads/) and run it.
2. **Download the app.** Open the
   [latest release page](https://github.com/haidaitoubaba/soil-mir-studio/releases/latest) and
   download the file ending in `-mac.tar.gz`, for example `soil-mir-studio-v0.8.0-mac.tar.gz`.
3. **Extract it.** Double-click the `.tar.gz` file. Move the extracted folder to a place you can write
   to, such as `Documents`.
4. **Start the app.** Open the folder and double-click `run_app.command`. A Terminal window opens.

The app is not signed by Apple. If macOS says it cannot verify `run_app.command`, click **Done**, open
**System Settings → Privacy & Security**, scroll down and click **Open Anyway** next to the message
about `run_app.command`. On older macOS versions you can instead Control-click the file, choose
**Open**, and confirm. You only need to do this once.

The first start takes several minutes while the packages are installed; Terminal shows the same
progress lines as on Windows (see [1.2](#12-install-and-launch-on-windows)). The app then opens in
your default browser.

## 1.4 Open, Stop and Restart the App

- **The terminal window is the app.** Keep the command window (Windows) or Terminal window (macOS)
  open while you work. Closing it stops the app.
- **The browser is only the screen.** The address is `http://127.0.0.1:` followed by a port number,
  printed in the terminal as **App URL**. `127.0.0.1` means your own computer: nothing is sent over
  the internet. If you close the browser tab, open that address again.
- **To stop the app**, close the terminal window, or click in it and press `Ctrl+C`.
- **To restart**, double-click `run_app.bat` or `run_app.command` again.
- **Internet access** is needed only the first time, and again after you install a new version.
- **Colour theme.** Choose **System**, **Light** or **Dark** under **⋮ → Settings → Theme** (the ⋮
  menu is at the top right of the window). The default follows your computer.
- **Collapse the sidebar** with the button at its top to make more room. In the narrow sidebar, hover
  over an icon to see the page name.

**Installing a new version.** Extract the new version to a new folder and start it from there. The
first start installs packages again. Projects are kept in your Documents folder, so the new version
finds them. Before you delete the old app folder, check that none of your data, QC folders or results
were saved inside it, and move them out if they were.

## 1.5 Follow the Worked Example

This exercise takes about 20 minutes and uses the example data in `example-data/`, next to this
manual in the app folder. If your app folder does not have it, download the repository as a ZIP
from the
[project page](https://github.com/haidaitoubaba/soil-mir-studio) (**Code → Download ZIP**) and use
`docs/user-manual/example-data`.

The example data are synthetic. They contain:

- `calibration_spectra/`: two scans for each of 30 soils (`SOIL-001_1.csv`, `SOIL-001_2.csv`, …).
  One scan of SOIL-007 holds extra water, and SOIL-024 has only one scan.
- `calibration_reference.xlsx`: worksheets **SOC** and **Clay** with measured values, a **Group**
  column (field site) and a **Property Metadata** sheet.
- `external_spectra/` and `external_reference.xlsx`: six new soils with measured SOC, for testing a
  model.

Copy the `example-data` folder to `Documents` first, so the app can write its results beside it.

**Task 1: check the repeat scans.**
Open **Spectral QC**. In **Setup**, enter or browse to the `calibration_spectra` folder and click
**Run QC**. *Checkpoint:* the **Samples** step reports that 28 of 30 physical samples passed, with
one **Fail** (SOIL-007) and one **Incomplete** (SOIL-024). See [Spectral QC](04-spectral-qc.md).

**Task 2: build a model.**
Open **Modeling**. In **Data**, enter the `calibration_spectra` folder, the
`calibration_reference.xlsx` workbook and a results folder (for example a new folder `Results`
inside `example-data`), then click **Check data**. In **Properties**, use **Select all** under
**Train**. In **Validation**, choose **K-fold Cross-Validation**. In **Train**, click
**Check and train**. *Checkpoint:* after a minute or two, **Results** shows R², RMSE and the other
validation metrics for SOC and Clay. See [Modeling](06-modeling.md).

This model uses every scan with a reference value, including SOIL-007 and SOIL-024: running QC alone
excludes nothing. To train on the QC-screened scans instead, save decisions in **Spectral QC →
Samples**, freeze them in **Calibration**, and select the frozen selection in **Modeling → Data**
([4.8](04-spectral-qc.md#48-calibration-freeze-a-reviewed-selection)).

**Task 3: predict new soils.**
Open **Predict**. In **Model**, enter the same results folder, choose the SOC model, click
**Preview selected model** and then **Use selected saved model**. In **Input and run**, keep
**External validation**, enter the `external_spectra` folder and `external_reference.xlsx`, choose
the **SOC** sheet and click **Run prediction**. *Checkpoint:* **Results** shows a prediction for each
of the six NEW samples and their validation metrics. See [Predict](07-predict.md).

**Task 4: find your work again.**
Open **Run History** and enter the same results folder. *Checkpoint:* your run appears in the
**Run Library** table. See [Run History](08-run-history.md).
