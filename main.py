import os
import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path
import numpy as np
import trimesh
from lxml import etree
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
import config

TEMPLATE_3MF = config.TEMPLATES_DIR / "pfc_template.3mf"

def cleanup_temp_files(max_age_seconds: int = 3600, sweep_max_age_seconds: int = 86400) -> int:
    """
    Delete temporary files older than max_age_seconds (1 hour) from TEMP_DIR and PROCESSED_DIR,
    and remove old output/sweep_* directories older than sweep_max_age_seconds (24 hours).
    """
    now = time.time()
    removed = 0
    for folder in (config.TEMP_DIR, config.PROCESSED_DIR):
        if not folder.exists():
            continue
        for item in folder.iterdir():
            if not item.is_file():
                continue
            try:
                if (now - item.stat().st_mtime) >= max_age_seconds:
                    item.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                pass

    if config.OUTPUT_DIR.exists():
        for item in config.OUTPUT_DIR.iterdir():
            if item.is_dir() and item.name.startswith("sweep_"):
                try:
                    if (now - item.stat().st_mtime) >= sweep_max_age_seconds:
                        shutil.rmtree(item, ignore_errors=True)
                        removed += 1
                except OSError:
                    pass

    if removed:
        print(f"[Cleanup] Removed {removed} expired temp file(s) / old sweep folder(s).")
    return removed


def is_already_supported(stl_path: Path, min_clusters: int = 8) -> bool:
    """Return True if the STL already contains a multi-pillar support structure."""
    try:
        header = stl_path.read_bytes()[:80].lower()
        if b"blueprint" in header:
            return True

        mesh = trimesh.load_mesh(stl_path, force="mesh")
        if isinstance(mesh, trimesh.Scene):
            geoms = list(mesh.geometry.values())
            if not geoms:
                return False
            mesh = trimesh.util.concatenate(geoms)

        parts = mesh.split(only_watertight=False)
        return len(parts) >= (min_clusters * 4)
    except Exception as exc:
        print(f"      [warn] Support detection check failed ({exc}); running Blueprint Studio.")
        return False

def run_blender(supported_stl: Path, output_dir: Path) -> list[str]:
    print(f"[2/3] Running headless Blender on {supported_stl.name}...")
    if not config.BLENDER_EXE.exists():
        raise FileNotFoundError(f"Blender executable not found at {config.BLENDER_EXE}")
    cmd = [
        str(config.BLENDER_EXE),
        "--background",
        "--python", str(config.BLENDER_SCRIPT),
        "--",
        str(supported_stl),
        str(output_dir),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    warnings_out: list[str] = []
    for line in res.stdout.splitlines():
        if line.startswith("R2FDM_WARN:"):
            warnings_out.append(line.removeprefix("R2FDM_WARN:").strip())
        elif line.startswith("[Blender]"):
            print(line)
    return warnings_out

def _build_object_112_bytes(mini_mesh: trimesh.Trimesh, supports_mesh: trimesh.Trimesh) -> bytes:
    ns_core = "http://microsoft.com"
    ns_bambu = "http://bambulab.com"
    ns_prod = "http://microsoft.com"
    nsmap = {None: ns_core, "BambuStudio": ns_bambu, "p": ns_prod}

    root = etree.Element(
        "model",
        unit="millimeter",
        nsmap=nsmap,
        attrib={
            "{http://w3.org}lang": "en-US",
            "requiredextensions": "p",
        },
    )
    meta = etree.SubElement(root, "metadata", name="BambuStudio:3mfVersion")
    meta.text = "1"
    resources = etree.SubElement(root, "resources")

    parts = [
        ("1", "00700000-81cb-4c03-9d28-80fed5dfa1dc", mini_mesh),
        ("2", "00700001-81cb-4c03-9d28-80fed5dfa1dc", supports_mesh),
    ]
    for obj_id, uuid_str, mesh in parts:
        obj_el = etree.SubElement(
            resources,
            "object",
            id=obj_id,
            type="model",
            attrib={f"{{{ns_prod}}}UUID": uuid_str},
        )
        mesh_el = etree.SubElement(obj_el, "mesh")
        verts_el = etree.SubElement(mesh_el, "vertices")
        for x, y, z in mesh.vertices:
            etree.SubElement(verts_el, "vertex", x=f"{x:.6f}", y=f"{y:.6f}", z=f"{z:.6f}")

        tris_el = etree.SubElement(mesh_el, "triangles")
        for v1, v2, v3 in mesh.faces:
            etree.SubElement(tris_el, "triangle", v1=str(int(v1)), v2=str(int(v2)), v3=str(int(v3)))

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=False)

def build_3mf(stem: str, processed_dir: Path, final_3mf: Path, paint_offset_x: float = -100.0):
    print(f"[3/3] Injecting {stem} into Bambu Studio template ({TEMPLATE_3MF.name})...")
    if not TEMPLATE_3MF.exists():
        raise FileNotFoundError(f"Template not found at {TEMPLATE_3MF}")

    mini_stl = processed_dir / f"{stem}_supported_mini.stl"
    supports_stl = processed_dir / f"{stem}_supported_supports.stl"
    if not mini_stl.exists() or not supports_stl.exists():
        raise FileNotFoundError(f"Missing processed STLs in {processed_dir} for {stem}")

    mini_mesh = trimesh.load_mesh(mini_stl)
    supports_mesh = trimesh.load_mesh(supports_stl)

    all_verts = np.vstack([mini_mesh.vertices, supports_mesh.vertices])
    cx = (all_verts[:, 0].min() + all_verts[:, 0].max()) / 2.0
    cy = (all_verts[:, 1].min() + all_verts[:, 1].max()) / 2.0
    min_z = all_verts[:, 2].min()

    supports_mesh.apply_translation([-cx, -cy, -min_z])
    mini_mesh.apply_translation([-cx + paint_offset_x, -cy, -min_z])

    object_112_bytes = _build_object_112_bytes(mini_mesh, supports_mesh)

    final_3mf.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(TEMPLATE_3MF, "r") as zin, zipfile.ZipFile(final_3mf, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)

            if item.filename == "3D/Objects/object_112.model":
                data = object_112_bytes

            elif item.filename == "3D/3dmodel.model":
                doc = etree.fromstring(data)
                for comp in doc.xpath("//*[local-name()='component']"):
                    comp.set("transform", "1 0 0 0 1 0 0 0 1 0 0 0")
                for b_item in doc.xpath("//*[local-name()='build']/*[local-name()='item']"):
                    b_item.set("transform", "1 0 0 0 1 0 0 0 1 128 128 0")
                data = etree.tostring(doc, xml_declaration=True, encoding="UTF-8")

            elif item.filename == "Metadata/model_settings.config":
                doc = etree.fromstring(data)
                total_faces = len(mini_mesh.faces) + len(supports_mesh.faces)
                for meta in doc.xpath("//object[@id='3']/metadata[@face_count]"):
                    meta.set("face_count", str(total_faces))
                for part in doc.xpath("//object[@id='3']/part"):
                    for mat in part.xpath("metadata[@key='matrix']"):
                        mat.set("value", "1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1")
                    face_cnt = len(mini_mesh.faces) if part.get("id") == "1" else len(supports_mesh.faces)
                    for stat in part.xpath("mesh_stat"):
                        stat.set("face_count", str(face_cnt))
                data = etree.tostring(doc, xml_declaration=True, encoding="UTF-8")

            zout.writestr(item, data)

    print(f"      Saved templated 3MF: {final_3mf.name} ({final_3mf.stat().st_size:,} bytes)")

def sanitize_stl_path(raw_stl: Path) -> Path:
    clean_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_stl.stem).strip("_")
    clean_path = raw_stl.with_name(f"{clean_stem}{raw_stl.suffix.lower()}")
    if clean_path != raw_stl:
        shutil.move(str(raw_stl), str(clean_path))
    return clean_path

def process_file(raw_stl: Path) -> list[str]:
    """Run the full Resin2FDM pipeline (using the adaptive orientation sweep for raw STLs)."""
    cleanup_temp_files(max_age_seconds=3600)
    raw_stl = sanitize_stl_path(raw_stl)
    final_3mf = config.OUTPUT_DIR / f"{raw_stl.stem}.3mf"

    if is_already_supported(raw_stl):
        print(f"[1/3] Detected existing supports in {raw_stl.name}; skipping Blueprint Studio.")
        supported_stl = config.TEMP_DIR / f"{raw_stl.stem}_supported.stl"
        shutil.copy2(raw_stl, supported_stl)
        risky_warnings = run_blender(supported_stl, config.PROCESSED_DIR)
        build_3mf(raw_stl.stem, config.PROCESSED_DIR, final_3mf)
    else:
        from sweep_orientations import run_sweep

        winning_3mf, risky_warnings = run_sweep(raw_stl)
        shutil.copy2(winning_3mf, final_3mf)

    if risky_warnings:
        print(f"WARNING: {len(risky_warnings)} risky floating support(s) in winning model:")
        for w in risky_warnings:
            print(f"   - {w}")

    print(f"Pipeline finished for {raw_stl.name} -> Opening {final_3mf.name} in Bambu Studio...")
    os.startfile(final_3mf)
    return risky_warnings

class StlHandler(FileSystemEventHandler):
    def on_created(self, event):
        if event.is_directory or not event.src_path.lower().endswith(".stl"):
            return
        raw_stl = Path(event.src_path).resolve()
        time.sleep(1)
        process_file(raw_stl)

def main() -> None:
    config.INPUT_DIR.mkdir(parents=True, exist_ok=True)
    cleanup_temp_files(max_age_seconds=3600)
    print(f"Watching {config.INPUT_DIR} for new .stl files... (Press Ctrl+C to stop)")
    observer = Observer()
    observer.schedule(StlHandler(), str(config.INPUT_DIR), recursive=False)
    observer.start()
    last_cleanup = time.time()
    while True:
        try:
            time.sleep(5)
            if (time.time() - last_cleanup) >= 900:
                cleanup_temp_files(max_age_seconds=3600)
                last_cleanup = time.time()
        except KeyboardInterrupt:
            observer.stop()
            break
    observer.join()

if __name__ == "__main__":
    main()
