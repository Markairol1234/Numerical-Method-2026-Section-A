# STABILIX — Installation Guide

STABILIX is a Windows desktop application written in Python. It can be run from source (this repository) or from the compiled Windows build (a separate release asset).

## Option A — Run from source

### Requirements
- Windows 10/11 with a working OpenGL graphics driver (the 3D views use VisPy/OpenGL).
- Python 3.14 or 3.15 (64-bit).
- About 300 MB free disk space for the Python packages.

### Steps
```powershell
# 1. Get the code
git clone <your-repository-url>
cd <repository-folder>

# 2. (Recommended) create an isolated environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install the pinned dependencies
python -m pip install -r requirements.txt

# 4. Launch STABILIX
python bridge_dashboard_1.1.py
```

The window titled **"STABILIX — Structural Analysis Software · Sydney Harbour Bridge (v1.1)"** opens after about 12–27 seconds. The status bar should read **"319 nodes / 852 members · NOT ANALYZED"**.

### About `requirements.txt` (please read)
`requirements.txt` is the project's original, unmodified dependency file:

| Package | Pinned in `requirements.txt` | Bundled in the compiled `STABILIX.exe` | Verified on the packaging laptop (Dec 2026) |
|---|---|---|---|
| Python | (README states 3.15) | 3.15 (`python315.dll`) | 3.14.7 |
| numpy | 2.5.4 | 2.5.4 | 2.5.2 |
| scipy | 1.18.1 | (bundled, version not listed) | 1.18.0 |
| openpyxl | 3.1.5 | — | 3.1.5 |
| PyQt6 | 6.12.0 | (bundled) | 6.11.0 |
| QtAwesome | 1.4.2 | 1.4.2 | 1.4.2 |
| vispy | 0.17.0 | 0.17.0 | 0.17.0 |

The application started, loaded the model and passed the small-model validation (913/913) on **both** the pinned build environment (compiled app) and the laptop versions shown above. If `pip install -r requirements.txt` cannot find an exact pinned version on your Python version, install the nearest available versions of the same packages. **[TEAM TO CONFIRM]** whether to keep the exact pins or relax them to minimum versions.

Optional, not required to run STABILIX: Blender 4.x/5.x (for the "Render in Blender" feature) — not installed or tested on the packaging laptop.

### Verify the installation (no bridge analysis)
```powershell
python -m unittest tests.test_independent_solver_validation tests.test_model_checks tests.test_connection_behavior
python tools/reproduce_benchmark.py
```
Expected: the tests pass, and the tool ends with `PASS: 31/31 comparisons within the provisional limits.`

## Option B — Compiled Windows build

The compiled application (`STABILIX.exe` with its `_internal/` folder, built with PyInstaller on 3 December 2026) is **`Stabilix App.zip`** (about 106 MB). Because it exceeds GitHub's 100 MB per-file limit, it cannot be committed; it would have to be attached to a GitHub Release.

> **Hold distribution.** The build bundles parsed standards text (`..PARSED/`) and the AISC/RISA data files, whose redistribution is unconfirmed. Share it only privately until licensing is clarified.

To run it: extract `Stabilix App.zip` to a folder (for example `C:\STABILIX`) and run `STABILIX.exe`.

Provenance: the build's engineering code (solver, model, sections, loads, combinations, benchmarks) is byte-identical to this repository. Branding and packaging differ slightly: window title "STABILIX | Structural Engineering and Analysis", a shorter About text, and a `launcher.py` entry point. See [PACKAGE_NOTES.md](PACKAGE_NOTES.md). The build was inspected but **not launched or tested** during packaging.

## Troubleshooting
- **Blank or black 3D view:** update the graphics driver; VisPy needs OpenGL.
- **Startup seems slow:** the bridge model, libraries and 3D views take 12–27 s to build. This is normal.
- **"Render in Blender" fails:** Blender is optional and not configured. Ignore this feature or install Blender and point STABILIX to `blender.exe` when asked.
