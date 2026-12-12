# 2. Home and Your Workspace

![The Home page with the project panel open](images/home.png)

## 2.1 Navigate the App

**Home** offers four shortcuts: **Check spectra (QC)**, **Clean up data**, **Build a model** and
**Predict**. They open Spectral QC, Cleanup, Modeling and Predict.

The **sidebar** lists the six pages. Spectral QC, Modeling, Predict and Run History show their steps
as buttons across the top; the highlighted button is the step you are on. Click an available step to
go there, or use **Next** where a step has it. In Cleanup, PCA must be finished before Half A, and Half
A before Half B. **Help**, below the pages, opens this manual in a new browser tab at the chapter for
the page you are on; your work in the app is not interrupted.

Things that work the same everywhere:

- **Paths.** Every file or folder field has a **Browse…** button that opens your system's file
  picker. You can also type or paste a path. On Windows, the spectra **Browse…** opens a folder
  picker; to use a single CSV or `.dpt` file, paste its path. On macOS, **Browse…** asks whether you
  want a folder or a file.
- **Tables.** The header row and the columns that name each row (such as Sample ID or File Name)
  stay in view while you scroll. Hover over a table to search it, download it as CSV or enlarge it.
- **Charts.** Drag a box to zoom in, scroll to zoom, drag with the pan tool to move, and double-click
  to reset. The camera icon saves a picture of the chart.
- **Lists with Select all and Unselect all.** Multi-choice lists have these two buttons underneath.
- **Your choices are remembered** while the app is open, so you can move between pages without
  losing them.

## 2.2 Projects

A project is an optional folder that keeps the outputs of one study together. Without a project, the
app works exactly the same; you just choose each output folder yourself.

- **Create a project.** On **Home**, open **New or open a project**, type a **Project name** and click
  **Create project**. The project is created in your Documents folder:
  `Documents/Soil MIR Studio/Projects/<project name>/`.
- **Open an existing project.** Enter or browse to its folder under **Project folder** and click
  **Open project**. Projects you have used appear under **Recent projects** on Home.
- **Close a project** with **Close project** on Home. Your files are not changed.

The name of the open project is shown on Home as **Current project**.

## 2.3 Where Your Files Go

With a project open, the app fills in these output folders for you:

| Task | Folder inside the project |
| --- | --- |
| Spectral QC reports, snapshots and frozen selections | `Spectral_QC/` |
| Cleanup sessions and cleaned datasets | `Cleanup/` |
| Model runs (also read by Run History) | `Results/` |
| Prediction workbooks | `Results/predictions/` |

A path you type or browse to always takes priority. Buttons such as **Use current project results**
fill in the project folder again.

With a project open, the app checks that each output folder can be written to and is not inside your
original spectra folder.

**Your original spectra are never changed.** Every page reads spectra files without writing to them.
Exports make copies or new files.

The app keeps a short list of recent projects and last-used paths in a hidden folder in your home
folder (`.soil_mir_app`), together with caches of spectra it has read. Deleting it clears these
lists; the caches are rebuilt when needed.
