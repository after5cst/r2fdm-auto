# r2fdm-auto

Automated **Resin2FDM** pipeline for Windows. Drop a miniature `.stl` into the drag-and-drop window (or `input/` folder) to automatically generate resin-style supports, separate and thicken them in Blender, and open a print-ready multi-part `.3mf` in Bambu Studio.

## How It Works

1. **Smart Orientation Sweep (`sweep_orientations.py` + `blueprint_auto.py`)**
   * Detects which way the miniature faces so the face and chest never tilt downward into supports.
   * Opens HeyGears **Blueprint Studio** once and tests `Flat` plus the 3 safe cardinal tilts (`20°` back, left, right), followed by the best adjacent diagonal (`14.1°`) if needed—exiting early if an orientation achieves zero floating support warnings.
   * Automatically skips Blueprint Studio if you drop an already-supported `.stl`.
2. **Blender Mesh Separation & Risk Check (`process_r2fdm.py`)**
   * Splits the miniature and supports into separate parts, thickens supports by `+0.05 mm`, and anchors a tiny build-plate level cube so the model stays elevated when split in Bambu Studio.
   * Flags any unbraced floating V-fans or lone pins (`Z > 2 mm`) in the GUI log with exact `(X, Y, Z)` coordinates.
3. **Bambu Studio Packaging (`main.py`)**
   * Injects the parts into `templates/pfc_template.3mf` (offsetting the miniature `-100 mm` on X for easy AMS painting), saves to `output/`, and opens it in Bambu Studio.
   * Automatically cleans up `temp/` files older than 1 hour and `output/sweep_*` folders older than 24 hours.

## Quick Start

```cmd
# Launch the drag-and-drop desktop window (recommended)
uv run python drop_gui.py

# Or run the headless folder watcher on input/
uv run python main.py
```

## Project Layout

* `drop_gui.py` — Always-on-top drag-and-drop window with live logs and amber support warnings
* `main.py` — Pipeline orchestrator, `.3mf` template builder, and temp cleanup
* `sweep_orientations.py` — Front-facing detector and adaptive multi-angle orientation scorer
* `blueprint_auto.py` — Single-session UI automation for HeyGears Blueprint Studio
* `process_r2fdm.py` — Headless Blender mesh splitter, thickener, and floating-support detector
* `config.py` — Paths to Blueprint Studio, Blender, and working directories
* `templates/pfc_template.3mf` — Base Bambu Studio `.3mf` with your slicer and support settings
