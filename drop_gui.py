import sys
sys.coinit_flags = 2
import warnings
warnings.filterwarnings("ignore", message="Apply externally defined coinit_flags")

import ctypes
import queue
import re
import shutil
import threading
import traceback
import tkinter as tk
from pathlib import Path
from tkinter import filedialog
from tkinterdnd2 import DND_FILES, TkinterDnD
import config

class _GuiStream:
    """Redirects stdout/stderr print() calls into the GUI log box."""
    def __init__(self, log_fn):
        self.log_fn = log_fn

    def write(self, text: str):
        if text.strip():
            self.log_fn(text.rstrip())

    def flush(self):
        pass

class DropApp(TkinterDnD.Tk):
    def __init__(self):
        super().__init__()
        self.title("Resin2FDM Drop Zone")
        self.geometry("460x380")
        self.resizable(True, True)
        self.configure(bg="#1e1e2e")
        # self.attributes("-topmost", True)

        self.job_queue: queue.Queue[Path] = queue.Queue()

        # Drop Zone Frame
        self.drop_frame = tk.Frame(
            self,
            bg="#2a2a3c",
            highlightbackground="#7aa2f7",
            highlightthickness=2,
            bd=0,
        )
        self.drop_frame.pack(fill="x", padx=14, pady=(14, 8))

        self.icon_label = tk.Label(
            self.drop_frame,
            text="⬇",
            font=("Segoe UI", 24, "bold"),
            fg="#7aa2f7",
            bg="#2a2a3c",
        )
        self.icon_label.pack(pady=(12, 0))

        self.main_label = tk.Label(
            self.drop_frame,
            text="Drop .STL file(s) here",
            font=("Segoe UI", 12, "bold"),
            fg="#cdd6f4",
            bg="#2a2a3c",
        )
        self.main_label.pack()

        self.sub_label = tk.Label(
            self.drop_frame,
            text="or click to browse",
            font=("Segoe UI", 9),
            fg="#a6adc8",
            bg="#2a2a3c",
            cursor="hand2",
        )
        self.sub_label.pack(pady=(0, 10))

        # Status Bar
        self.status_var = tk.StringVar(value="Ready — waiting for STL")
        self.status_label = tk.Label(
            self,
            textvariable=self.status_var,
            font=("Segoe UI", 9, "bold"),
            fg="#a6e3a1",
            bg="#1e1e2e",
            anchor="w",
        )
        self.status_label.pack(fill="x", padx=16, pady=(0, 4))

        # Scrollable Live Log Box
        log_frame = tk.Frame(self, bg="#181825")
        log_frame.pack(fill="both", expand=True, padx=14, pady=(0, 14))

        scrollbar = tk.Scrollbar(log_frame)
        scrollbar.pack(side="right", fill="y")

        self.log_text = tk.Text(
            log_frame,
            height=9,
            bg="#181825",
            fg="#bac2de",
            font=("Consolas", 8),
            relief="flat",
            wrap="word",
            yscrollcommand=scrollbar.set,
            state="disabled",
        )
        self.log_text.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        scrollbar.config(command=self.log_text.yview)

        # Redirect print() output into the live log box
        sys.stdout = _GuiStream(self._append_log)
        sys.stderr = _GuiStream(self._append_log)

        for widget in (self.drop_frame, self.icon_label, self.main_label, self.sub_label):
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind("<<Drop>>", self.on_drop)
            widget.dnd_bind("<<DragEnter>>", self.on_drag_enter)
            widget.dnd_bind("<<DragLeave>>", self.on_drag_leave)
            widget.bind("<Button-1>", self.on_browse)

        threading.Thread(target=self._worker_loop, daemon=True).start()

    def _append_log(self, msg: str):
        def _insert():
            self.log_text.configure(state="normal")
            self.log_text.insert("end", msg + "\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        self.after(0, _insert)

    def on_drag_enter(self, event):
        self.drop_frame.configure(highlightbackground="#a6e3a1", bg="#313244")
        for w in (self.icon_label, self.main_label, self.sub_label):
            w.configure(bg="#313244")

    def on_drag_leave(self, event):
        self.drop_frame.configure(highlightbackground="#7aa2f7", bg="#2a2a3c")
        for w in (self.icon_label, self.main_label, self.sub_label):
            w.configure(bg="#2a2a3c")

    def on_browse(self, event):
        paths = filedialog.askopenfilenames(
            title="Select STL file(s)",
            filetypes=[("STL Files", "*.stl"), ("All Files", "*.*")],
        )
        if paths:
            self._enqueue_files([Path(p) for p in paths])

    def on_drop(self, event):
        self.on_drag_leave(event)
        raw_paths = self.tk.splitlist(event.data)
        stl_paths = [Path(p) for p in raw_paths if p.lower().endswith(".stl")]
        if not stl_paths:
            self._set_status("Ignored: please drop .stl files only", "#f38ba8")
            return
        self._enqueue_files(stl_paths)

    def _enqueue_files(self, paths: list[Path]):
        for src in paths:
            clean_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", src.stem).strip("_")
            dest = config.INPUT_DIR / f"{clean_stem}{src.suffix.lower()}"
            if src.resolve() != dest.resolve():
                shutil.copy2(src, dest)
            self.job_queue.put(dest)
            self._append_log(f"Queued: {dest.name}")
        self._set_status(f"Queued {len(paths)} file(s)...", "#89b4fa")

    def _set_status(self, text: str, color: str = "#a6e3a1"):
        self.after(0, lambda: (self.status_var.set(text), self.status_label.configure(fg=color)))

    def _worker_loop(self):
        from main import process_file, cleanup_temp_files
        cleanup_temp_files(max_age_seconds=3600)
        
        while True:
            stl_path = self.job_queue.get()
            try:
                self._set_status(f"Running: {stl_path.name}...", "#f9e2af")
                warnings_list = process_file(stl_path)
                if warnings_list:
                    self._set_status(
                        f"Done with {len(warnings_list)} support warning(s) — check log!",
                        "#fab387",
                    )
                else:
                    self._set_status(f"Done! Opened {stl_path.stem}.3mf in Bambu Studio", "#a6e3a1")
            except Exception as exc:
                self._set_status(f"Failed on {stl_path.name}: {exc}", "#f38ba8")
                self._append_log(traceback.format_exc())
            finally:
                self.job_queue.task_done()


if __name__ == "__main__":
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Global\\Resin2FDMDropZoneMutex")
    if ctypes.windll.kernel32.GetLastError() == 183:
        hwnd = ctypes.windll.user32.FindWindowW(None, "Resin2FDM Drop Zone")
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 9)
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        sys.exit(0)

    app = DropApp()
    app.mainloop()
