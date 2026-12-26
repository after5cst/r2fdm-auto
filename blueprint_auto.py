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
    model_item = win.child_window(title=model_label, control_type="Text", found_index=0)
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

class BlueprintSession:
    """Keeps a single Blueprint Studio session open across multiple orientations."""

    def __init__(self, raw_stl: Path):
        self.raw_stl = raw_stl
        self.model_label = f"{raw_stl.stem} #0"
        self.win = None
        self._preset_selected = False
        self._cur_x = 0.0
        self._cur_y = 0.0

    def __enter__(self):
        if not config.BLUEPRINT_EXE.exists():
            raise FileNotFoundError(f"Blueprint executable not found at {config.BLUEPRINT_EXE}")

        kill_blueprint()
        time.sleep(1)

        print(f"[1/3] Launching Blueprint Studio session for {self.raw_stl.name}...")
        subprocess.Popen([str(config.BLUEPRINT_EXE), "--force-renderer-accessibility"])
        time.sleep(3)

        app = Application(backend="uia").connect(title="Blueprint", timeout=15)
        self.win = app.window(title="Blueprint")
        self.win.set_focus()

        # 1. Open 'Painted For Combat' project card
        self.win.child_window(title="Painted For Combat", control_type="Text", found_index=0).double_click_input()
        time.sleep(4)

        # 2. Import raw STL once and wait until loaded & selected
        self.win.child_window(
            title="Drag & Drop file(s) to start or click to import file(s) !",
            control_type="Text",
        ).click_input()
        open_dlg = self.win.child_window(control_type="Window", found_index=0)
        open_dlg.wait("visible", timeout=15)
        time.sleep(0.5)
        _paste_path_and_enter(self.raw_stl)

        _wait_for_model_loaded(self.win, self.model_label, timeout=90)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        kill_blueprint()

    def _dismiss_support_removal_popup(self) -> bool:
        """Dismiss Blueprint's 'remove existing supports' modal dialog if shown. Returns True if dismissed."""
        for btn_label in ("Confirm", "OK", "Yes"):
            btn = self.win.child_window(title=btn_label, control_type="Button")
            if btn.exists(timeout=0.4):
                btn.click_input()
                time.sleep(0.8)
                return True
        return False

    def _apply_axis_delta(self, model_item, axis_index: int, delta_deg: float) -> None:
        """Open Prepare -> Rotate and apply delta_deg to axis_index (0=X, 1=Y, 2=Z) sorted by screen position."""
        self.win.set_focus()
        time.sleep(0.3)
        self.win.child_window(title="Prepare", control_type="Button").click_input()
        time.sleep(0.8)
        model_item.click_input()
        time.sleep(0.4)

        rotate_btn = self.win.child_window(title="Rotate", control_type="Button")
        rotate_btn.wait("visible", timeout=10)
        rotate_btn.click_input()
        time.sleep(0.6)

        visible_edits = []
        for e in self.win.descendants(control_type="Edit"):
            r = e.rectangle()
            if r.width() > 20 and r.height() > 10:
                visible_edits.append((r.top, r.left, e))
        visible_edits.sort(key=lambda item: (item[0], item[1]))

        if len(visible_edits) <= axis_index:
            raise RuntimeError(f"Expected at least {axis_index + 1} visible Rotate Edit boxes, found {len(visible_edits)}")

        target_edit = visible_edits[axis_index][2]
        target_edit.click_input()
        send_keys(f"^a{delta_deg}{{ENTER}}")
        time.sleep(0.8)

        # If Blueprint popped up "remove supports", it discarded the rotation—re-apply it now!
        if self._dismiss_support_removal_popup():
            target_edit.click_input()
            send_keys(f"^a{delta_deg}{{ENTER}}")
            time.sleep(0.8)

    def generate_for_angle(self, supported_stl: Path, tilt_x_deg: float, tilt_y_deg: float) -> Path:
        if supported_stl.exists():
            supported_stl.unlink()

        self.win.set_focus()
        model_item = self.win.child_window(title=self.model_label, control_type="Text", found_index=0)

        delta_x = round(tilt_x_deg - self._cur_x, 2)
        delta_y = round(tilt_y_deg - self._cur_y, 2)

        if delta_x != 0.0:
            self._apply_axis_delta(model_item, axis_index=0, delta_deg=delta_x)
        if delta_y != 0.0:
            self._apply_axis_delta(model_item, axis_index=1, delta_deg=delta_y)

        self._cur_x = tilt_x_deg
        self._cur_y = tilt_y_deg

        # Switch to Support -> Auto-Support -> select preset once -> Generate
        self.win.child_window(title="Support", control_type="Button").click_input()
        time.sleep(0.8)
        self.win.child_window(title="Auto-Support", control_type="Button").click_input()
        time.sleep(0.8)

        if not self._preset_selected:
            self.win.child_window(title="Presets", control_type="Button").click_input()
            time.sleep(1.0)
            self.win.descendants(title="Painted For Combat", control_type="Text")[-1].click_input()
            time.sleep(1.2)
            self._preset_selected = True

        gen_btn = self.win.child_window(title="Generate", control_type="Button")
        gen_btn.wait("visible", timeout=10)
        gen_btn.click_input()
        time.sleep(2.5)

        del_btn = self.win.child_window(title="Delete ALL Supports", control_type="Button")
        # Retry Generate once if the first click was swallowed while the preset finished loading
        if not del_btn.is_enabled():
            time.sleep(1.0)
            if not del_btn.is_enabled():
                gen_btn.click_input()
                time.sleep(2.5)

        for _ in range(300):
            if del_btn.is_enabled():
                break
            time.sleep(1)
        else:
            raise TimeoutError("Timed out waiting for Blueprint Studio Auto-Support to finish.")
        time.sleep(0.8)

        # Export Selected Model As -> One STL File (*.stl)
        self.win.set_focus()
        model_item.click_input()
        time.sleep(0.4)
        self.win.child_window(title="keyboard_arrow_down", control_type="Text", found_index=0).click_input()
        time.sleep(0.8)
        self.win.child_window(title="Export Selected Model As", control_type="Text").click_input()
        time.sleep(0.4)
        self.win.child_window(title="One STL File (*.stl)", control_type="Text").click_input()

        save_dlg = self.win.child_window(control_type="Window", found_index=0)
        save_dlg.wait("visible", timeout=15)
        time.sleep(0.5)

        _paste_path_and_enter(supported_stl)
        last_size = -1
        stable_ticks = 0
        for _ in range(480):
            if supported_stl.exists():
                cur_size = supported_stl.stat().st_size
                if cur_size > 0:
                    # Short-circuit immediately when Blueprint displays 'Save Successful.'
                    if self.win.child_window(title="Save Successful.", control_type="Text").exists(timeout=0.05):
                        break
                    if cur_size == last_size:
                        stable_ticks += 1
                        if stable_ticks >= 2:
                            break
                    else:
                        stable_ticks = 0
                    last_size = cur_size
            time.sleep(0.2)
        else:
            raise TimeoutError(f"Timed out waiting for exported STL at {supported_stl}")

        print(f"      Exported supported STL: {supported_stl.name} ({supported_stl.stat().st_size:,} bytes)")
        return supported_stl

def run_blueprint(
    raw_stl: Path,
    supported_stl: Path,
    tilt_x_deg: float = -20.0,
    tilt_y_deg: float = 0.0,
) -> Path:
    """Single-model wrapper using BlueprintSession."""
    with BlueprintSession(raw_stl) as session:
        return session.generate_for_angle(supported_stl, tilt_x_deg=tilt_x_deg, tilt_y_deg=tilt_y_deg)
