import os
from pathlib import Path

BASE_DIR = Path(__file__).parent.resolve()
INPUT_DIR = BASE_DIR / "input"
TEMP_DIR = BASE_DIR / "temp"
PROCESSED_DIR = TEMP_DIR / "processed"
TEMPLATES_DIR = BASE_DIR / "templates"
OUTPUT_DIR = BASE_DIR / "output"
BLENDER_SCRIPT = BASE_DIR / "process_r2fdm.py"

def _find_blueprint() -> Path:
    if env := os.getenv("BLUEPRINT_EXE"):
        return Path(env)
    candidates = [
        Path.home() / "AppData/Local/Programs/Blueprint Studio/Blueprint Studio.exe",
        Path("C:/Program Files/HeyGears/Blueprint Studio/Blueprint Studio.exe"),
    ]
    for c in candidates:
        if c.exists():
            return c
    return candidates[0]

def _find_blender() -> Path:
    if env := os.getenv("BLENDER_EXE"):
        return Path(env)
    bf_dir = Path("C:/Program Files/Blender Foundation")
    if bf_dir.exists():
        exes = sorted(bf_dir.glob("Blender*/blender.exe"), reverse=True)
        if exes:
            return exes[0]
    return Path("blender.exe")

BLUEPRINT_EXE = _find_blueprint()
BLENDER_EXE = _find_blender()
