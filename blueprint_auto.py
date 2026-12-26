import subprocess
import time
from pathlib import Path
from pywinauto import Application
from pywinauto.keyboard import send_keys
import config

def kill_blueprint() -> None:
    """Force-close Blueprint Studio without saving changes to keep the template project clean."""
    subprocess.run(
        ["taskkill", "/F", "/IM", "Blueprint Studio.exe"],
        capture_output=True,
        check=False,
    )

def _paste_path_and_enter(file_path: Path) -> None:
    """Copy exact path to Windows clipboard via PowerShell and paste with Ctrl+V to avoid send_keys special-char issues."""
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Set-Clipboard", "-Value", str(file_path.resolve())],
        check=True,
    )
    time.sleep(0.2)
    send_keys("^v{ENTER}")

def _wait_for_model_loaded(win, model_label: str, timeout: int = 90) -> None:
    """Wait until the model appears in Model List, click it to select it, and verify Triangles count is populated."""
    model_item = win.child_window(title=model_label, control_type="Text")
    model_item.wait("visible", timeout=timeout)

    for _ in range(timeout * 2):
        try:
            model_item.click_input()
        except Exception:
            pass
        texts = [el.window_text().strip() for el in win.descendants(control_type="Text")]
        if "Triangles :" in texts:
            idx = texts.index("Triangles :")
            if idx + 1 < len(texts) and texts[idx + 1].isdigit() and int(texts[idx + 1]) > 0:
                time.sleep(0.5)
                return
        time.sleep(0.5)
    raise TimeoutError(f"Timed out waiting for {model_label} mesh geometry to finish loading.")

def run_blueprint(
    raw_stl: Path,
    supported_stl: Path,
    tilt_x_deg: float = -20.0,
    tilt_y_deg: float = 0.0,
) -> Path:
    """
    Automate HeyGears Blueprint Studio:
    1. Open 'Painted For Combat' project
    2. Import raw_stl and wait for it to finish loading and selecting
    3. Rotate model on X and/or Y axis
    4. Support -> Auto-Support -> Presets -> Painted For Combat -> Generate
    5. Export Selected Model As -> One STL File (*.stl)
    6. Force-close Blueprint Studio cleanly
    """
    if not config.BLUEPRINT_EXE.exists():
        raise FileNotFoundError(f"Blueprint executable not found at {config.BLUEPRINT_EXE}")

    if supported_stl.exists():
        supported_stl.unlink()

    kill_blueprint()
    time.sleep(1)

    print(f"[1/3] Launching Blueprint Studio for {raw_stl.name} (X={tilt_x_deg}°, Y={tilt_y_deg}°)...")
    subprocess.Popen([str(config.BLUEPRINT_EXE), "--force-renderer-accessibility"])
    time.sleep(3)

    try:
        app = Application(backend="uia").connect(title="Blueprint", timeout=15)
        win = app.window(title="Blueprint")
        win.set_focus()

        # 1. Open 'Painted For Combat' project card
        win.child_window(title="Painted For Combat", control_type="Text", found_index=0).double_click_input()
        time.sleep(4)

        # 2. Import raw STL and wait until mesh geometry finishes loading and is selected
        win.child_window(
            title="Drag & Drop file(s) to start or click to import file(s) !",
            control_type="Text",
        ).click_input()
        open_dlg = win.child_window(control_type="Window", found_index=0)
        open_dlg.wait("visible", timeout=15)
        time.sleep(0.5)
        _paste_path_and_enter(raw_stl)

        model_label = f"{raw_stl.stem} #0"
        _wait_for_model_loaded(win, model_label, timeout=90)

        # 3. Rotate on X and/or Y if non-zero
        if tilt_x_deg != 0.0 or tilt_y_deg != 0.0:
            rotate_btn = win.child_window(title="Rotate", control_type="Button")
            rotate_btn.click_input()
            x_box = win.child_window(control_type="Edit", found_index=0)
            x_box.wait("visible", timeout=10)

            if tilt_x_deg != 0.0:
                x_box.click_input()
                send_keys(f"^a{tilt_x_deg}{{ENTER}}")
                time.sleep(0.5)

            if tilt_y_deg != 0.0:
                y_box = win.child_window(control_type="Edit", found_index=1)
                y_box.click_input()
                send_keys(f"^a{tilt_y_deg}{{ENTER}}")
                time.sleep(0.5)

            time.sleep(0.5)

        # 4. Support -> Auto-Support -> Presets -> Painted For Combat -> Generate
        win.child_window(title="Support", control_type="Button").click_input()
        time.sleep(1)
        win.child_window(title="Auto-Support", control_type="Button").click_input()
        time.sleep(1)
        win.child_window(title="Presets", control_type="Button").click_input()
        time.sleep(1)
        win.descendants(title="Painted For Combat", control_type="Text")[-1].click_input()
        time.sleep(1)

        win.child_window(title="Generate", control_type="Button").click_input()
        time.sleep(2.5)
        del_btn = win.child_window(title="Delete ALL Supports", control_type="Button")
        for _ in range(300):
            if del_btn.is_enabled():
                break
            time.sleep(1)
        else:
            raise TimeoutError("Timed out waiting for Blueprint Studio Auto-Support to finish.")
        time.sleep(1)

        # 5. Select model -> Export Selected Model As -> One STL File (*.stl)
        win.set_focus()
        model_item = win.child_window(title=model_label, control_type="Text")
        model_item.click_input()
        time.sleep(0.5)
        win.child_window(title="keyboard_arrow_down", control_type="Text", found_index=0).click_input()
        time.sleep(1)
        win.child_window(title="Export Selected Model As", control_type="Text").click_input()
        time.sleep(0.5)
        win.child_window(title="One STL File (*.stl)", control_type="Text").click_input()

        # Wait for the Windows Save As dialog to appear before pasting the output path
        save_dlg = win.child_window(control_type="Window", found_index=0)
        save_dlg.wait("visible", timeout=15)
        time.sleep(0.5)

        # 6. Paste output path in Windows Save dialog and wait until file finishes writing
        _paste_path_and_enter(supported_stl)
        last_size = -1
        stable_ticks = 0
        for _ in range(240):
            if supported_stl.exists():
                cur_size = supported_stl.stat().st_size
                if cur_size > 0 and cur_size == last_size:
                    stable_ticks += 1
                    if stable_ticks >= 3:
                        break
                else:
                    stable_ticks = 0
                last_size = cur_size
            time.sleep(0.5)
        else:
            raise TimeoutError(f"Timed out waiting for exported STL at {supported_stl}")

        print(f"      Exported supported STL: {supported_stl.name} ({supported_stl.stat().st_size:,} bytes)")
        return supported_stl

    finally:
        kill_blueprint()
