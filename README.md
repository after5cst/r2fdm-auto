# Resin2FDM Automated Pipeline (`r2fdm-auto`)

Automates Painted4Combat's resin-style support workflow for FDM miniature printing on Windows:

`raw .stl -> HeyGears Blueprint Studio -> headless Blender -> templated .3mf -> Bambu Studio`

## Features
1. **Single-Instance Drag-and-Drop GUI (`drop_gui.py` & `Launch_R2FDM.vbs`)**:
   * Drag and drop one or multiple `.stl` files straight from Windows File Explorer (or click to browse).
   * Automatically sanitizes special characters (such as `+` or spaces) in filenames, queues batch drops sequentially, and displays live stage logs.
   * Enforces a single running instance via a Windows named mutex and focuses the existing window if clicked again.
2. **Stage 1 — Blueprint Studio Automation (`blueprint_auto.py`)**:
   * Launches HeyGears Blueprint Studio (`--force-renderer-accessibility`), opens the empty `Painted For Combat` project, imports the raw `.stl`, waits for mesh selection, tilts `-20°` on the X-axis, applies the `Painted For Combat` Auto-Support preset, generates supports, exports a single `.stl` to `temp/`, and force-closes Blueprint Studio without saving changes.
3. **Stage 2 — Headless Blender Processing (`process_r2fdm.py`)**:
   * Runs Blender headlessly (`--background`) to separate loose mesh islands, isolates the miniature from support pillars, joins and thickens supports outward by `0.05 mm`, adds a `Z=0` level cube under the miniature so it stays elevated when split, and exports paired `_mini.stl` and `_supports.stl` files to `temp/processed/`.
4. **Stage 3 — Bambu Studio Template Injection (`main.py`)**:
   * Injects both meshes into `templates/pfc_template.3mf` using `lxml` (preserving your `PFC 0.08mm High Quality @BBL P3C` profile, AMS filament slots, and per-part `Supports` overrides), shifts `Miniature` `-100 mm` on the X-axis for unobstructed color painting, saves the `.3mf` to `output/`, and opens it automatically in Bambu Studio.

---

## Prerequisites & Setup

* **Python & `uv`**: Managed via `uv` (Python 3.12+). Dependencies (`pywinauto`, `pyautogui`, `opencv-python`, `pillow`, `watchdog`, `trimesh`, `lxml`, `networkx`, `tkinterdnd2`) are defined in `pyproject.toml`.
* **HeyGears Blueprint Studio**:
  * Requires a saved recent project named **`Painted For Combat`** with an **empty** build plate.
  * Requires a saved support preset named **`Painted For Combat`**.
* **Blender (Standard Desktop Build)**:
  * Must be the standard desktop installation (`C:\Program Files\Blender Foundation\Blender X.X\blender.exe`), not the Microsoft Store/MSIX build.
* **Bambu Studio Template (`templates/pfc_template.3mf`)**:
  * A single-plate `.3mf` containing one `Assembly` object with two parts (`Miniature` as `objectid="1"` and `Supports` as `objectid="2"`) configured with your `PFC 0.08mm High Quality @BBL P3C` preset and per-part support overrides.
* **Paths (`config.py`)**: Verify `BLUEPRINT_EXE` and `BLENDER_EXE` match your local installation paths.

---

## Usage

### 1. Desktop Drop Zone (Recommended)
* Double-click **`Launch_R2FDM.vbs`** (or click its pinned Windows taskbar shortcut) to launch the drop zone with no console window.
* Drag one or more `.stl` files from File Explorer into the window. Each model will process sequentially and pop open in Bambu Studio as it finishes.

### 2. Headless Folder Watcher (CLI)
```cmd
uv run python main.py
```
Watches `input/` for newly added `.stl` files and processes them automatically. Press `Ctrl+C` to stop.

### 3. Slicing Workflow in Bambu Studio
1. When Bambu Studio opens `output/<ModelName>.3mf`, the `Miniature` part sits **100 mm to the left** of `Supports` for easy AMS color painting.
2. Paint the miniature as desired.
3. Select the **`Miniature`** part (under **Objects**), open the **Move** tool (`M`), and add **`+100` mm** to its **X** coordinate so it snaps back into the support cradle.
4. Click **Slice plate** and print.
