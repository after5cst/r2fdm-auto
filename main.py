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
from blueprint_auto import run_blueprint

TEMPLATE_3MF = config.TEMPLATES_DIR / "pfc_template.3mf"

def run_blender(supported_stl: Path, output_dir: Path):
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
    subprocess.run(cmd, check=True)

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

def process_file(raw_stl: Path):
    raw_stl = sanitize_stl_path(raw_stl)
    supported_stl = config.TEMP_DIR / f"{raw_stl.stem}_supported.stl"
    final_3mf = config.OUTPUT_DIR / f"{raw_stl.stem}.3mf"

    run_blueprint(raw_stl, supported_stl)
    run_blender(supported_stl, config.PROCESSED_DIR)
    build_3mf(raw_stl.stem, config.PROCESSED_DIR, final_3mf)

    print(f"Pipeline finished for {raw_stl.name} -> Opening in Bambu Studio...")
    os.startfile(final_3mf)

class StlHandler(FileSystemEventHandler):
    def on_created(self, event):
        if event.is_directory or not event.src_path.lower().endswith(".stl"):
            return
        raw_stl = Path(event.src_path).resolve()
        time.sleep(1)
        process_file(raw_stl)

if __name__ == "__main__":
    print(f"Watching {config.INPUT_DIR} for new .stl files... (Press Ctrl+C to stop)")
    observer = Observer()
    observer.schedule(StlHandler(), str(config.INPUT_DIR), recursive=False)
    observer.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observer.stop()
    observer.join()
