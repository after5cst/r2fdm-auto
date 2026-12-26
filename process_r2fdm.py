import sys
import bpy
import bmesh
from mathutils import Vector
from pathlib import Path

def get_args():
    argv = sys.argv
    if "--" not in argv:
        raise ValueError("Missing '--' separator for CLI arguments.")
    args = argv[argv.index("--") + 1:]
    supported_stl = Path(args[0]).resolve()
    out_dir = Path(args[1]).resolve()
    thicken_mm = float(args[2]) if len(args) > 2 else 0.05
    return supported_stl, out_dir, thicken_mm

def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)

def create_level_cube(target_obj, size_xy: float = 0.4, height_z: float = 0.2):
    """
    Create a tiny anchor cube at Z=0 directly beneath the miniature's footprint
    so Bambu Studio does not drop the elevated miniature onto the build plate when split.
    """
    bbox_world = [target_obj.matrix_world @ Vector(corner) for corner in target_obj.bound_box]
    center_x = sum(v.x for v in bbox_world) / 8.0
    center_y = sum(v.y for v in bbox_world) / 8.0

    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x = center_x + (v.co.x * size_xy)
        v.co.y = center_y + (v.co.y * size_xy)
        v.co.z = (v.co.z + 0.5) * height_z  # Sits flush from Z=0.0 to Z=height_z

    mesh = bpy.data.meshes.new("LevelCubeMesh")
    bm.to_mesh(mesh)
    bm.free()

    cube_obj = bpy.data.objects.new("LevelCube", mesh)
    bpy.context.collection.objects.link(cube_obj)
    return cube_obj

def main():
    supported_stl, out_dir, thicken_mm = get_args()
    out_dir.mkdir(parents=True, exist_ok=True)
    clear_scene()

    print(f"[Blender] Importing {supported_stl.name}...")
    bpy.ops.wm.stl_import(filepath=str(supported_stl))

    imported_objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not imported_objs:
        raise RuntimeError("No mesh objects imported from STL.")

    main_obj = imported_objs[0]
    bpy.context.view_layer.objects.active = main_obj
    main_obj.select_set(True)

    # 1. Split mesh into loose islands (miniature vs. support pillars/raft)
    print("[Blender] Separating loose parts...")
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.separate(type="LOOSE")
    bpy.ops.object.mode_set(mode="OBJECT")

    loose_parts = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    print(f"[Blender] Found {len(loose_parts)} loose mesh islands.")

    # 2. Identify the miniature as the island with the highest vertex count
    loose_parts.sort(key=lambda o: len(o.data.vertices), reverse=True)
    mini_obj = loose_parts[0]
    support_objs = loose_parts[1:]

    if not support_objs:
        raise RuntimeError("No separate support islands detected after splitting loose parts.")

    # 3. Join all support islands into one object and thicken outward along normals
    print(f"[Blender] Joining {len(support_objs)} support islands and thickening by {thicken_mm} mm...")
    bpy.ops.object.select_all(action="DESELECT")
    for s in support_objs:
        s.select_set(True)
    bpy.context.view_layer.objects.active = support_objs[0]
    if len(support_objs) > 1:
        bpy.ops.object.join()
    supports_obj = bpy.context.view_layer.objects.active
    supports_obj.name = "Supports"

    if thicken_mm > 0:
        disp = supports_obj.modifiers.new(name="ThickenSupports", type="DISPLACE")
        disp.strength = thicken_mm
        disp.mid_level = 0.0
        bpy.ops.object.modifier_apply(modifier=disp.name)

    # 4. Add Level Cube at Z=0 and join it with the miniature
    print("[Blender] Adding Z=0 level cube to miniature...")
    level_cube = create_level_cube(mini_obj)
    bpy.ops.object.select_all(action="DESELECT")
    mini_obj.select_set(True)
    level_cube.select_set(True)
    bpy.context.view_layer.objects.active = mini_obj
    bpy.ops.object.join()
    mini_obj.name = "Miniature"

    # 5. Export paired STLs for Stage 3 (.3mf packaging)
    mini_out = out_dir / f"{supported_stl.stem}_mini.stl"
    supports_out = out_dir / f"{supported_stl.stem}_supports.stl"

    bpy.ops.object.select_all(action="DESELECT")
    mini_obj.select_set(True)
    bpy.ops.wm.stl_export(filepath=str(mini_out), export_selected_objects=True)

    bpy.ops.object.select_all(action="DESELECT")
    supports_obj.select_set(True)
    bpy.ops.wm.stl_export(filepath=str(supports_out), export_selected_objects=True)

    print(f"[Blender] Exported:\n  - {mini_out.name}\n  - {supports_out.name}")

if __name__ == "__main__":
    main()
