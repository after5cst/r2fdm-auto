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

def create_level_cube(target_obj, min_plate_z: float, size_xy: float = 0.4, height_z: float = 0.2):
    """
    Create a tiny anchor cube flush with the bottom of the support raft (min_plate_z)
    directly beneath the miniature's footprint so Bambu Studio does not drop the elevated
    miniature onto the build plate when split.
    """
    bbox_world = [target_obj.matrix_world @ Vector(corner) for corner in target_obj.bound_box]
    center_x = sum(v.x for v in bbox_world) / 8.0
    center_y = sum(v.y for v in bbox_world) / 8.0

    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x = center_x + (v.co.x * size_xy)
        v.co.y = center_y + (v.co.y * size_xy)
        v.co.z = min_plate_z + ((v.co.z + 0.5) * height_z)

    mesh = bpy.data.meshes.new("LevelCubeMesh")
    bm.to_mesh(mesh)
    bm.free()

    cube_obj = bpy.data.objects.new("LevelCube", mesh)
    bpy.context.collection.objects.link(cube_obj)
    return cube_obj

def _world_bounds(obj):
    pts = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    xs = [p.x for p in pts]
    ys = [p.y for p in pts]
    zs = [p.z for p in pts]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))

def _find_and_reinforce_risky_nubs(support_objs, extra_thicken_mm: float = 0.25) -> list[str]:
    """
    Single source of truth for detecting & reinforcing unstable floating supports:
    - Inverted V-fans: floating (Z_min > 2.0 mm), pinched bottom footprint (< 2.6 mm), wider top (> 1.3x bottom)
    - Lone unbraced pins: floating (Z_min > 2.0 mm) with narrow overall XY footprint (< 1.8 mm)
    """
    warnings_out: list[str] = []
    if not support_objs:
        return warnings_out

    bounds = [_world_bounds(o) for o in support_objs]
    min_plate_z = min(b[0][2] for b in bounds)

    n = len(support_objs)
    adj = {i: [] for i in range(n)}
    for i in range(n):
        b1_min, b1_max = bounds[i]
        for j in range(i + 1, n):
            b2_min, b2_max = bounds[j]
            if (
                b1_min[0] - 0.1 <= b2_max[0] and b2_min[0] - 0.1 <= b1_max[0]
                and b1_min[1] - 0.1 <= b2_max[1] and b2_min[1] - 0.1 <= b1_max[1]
                and b1_min[2] - 0.1 <= b2_max[2] and b2_min[2] - 0.1 <= b1_max[2]
            ):
                adj[i].append(j)
                adj[j].append(i)

    visited = set()
    for i in range(n):
        if i in visited:
            continue
        comp = []
        stack = [i]
        visited.add(i)
        while stack:
            curr = stack.pop()
            comp.append(curr)
            for nxt in adj[curr]:
                if nxt not in visited:
                    visited.add(nxt)
                    stack.append(nxt)

        total_tris = sum(len(support_objs[idx].data.polygons) for idx in comp)
        if total_tris < 60:
            continue

        c_min_x = min(bounds[idx][0][0] for idx in comp)
        c_min_y = min(bounds[idx][0][1] for idx in comp)
        c_min_z = min(bounds[idx][0][2] for idx in comp) - min_plate_z
        c_max_x = max(bounds[idx][1][0] for idx in comp)
        c_max_y = max(bounds[idx][1][1] for idx in comp)
        c_max_z = max(bounds[idx][1][2] for idx in comp) - min_plate_z

        if c_min_z <= 2.0:
            continue

        span_x = c_max_x - c_min_x
        span_y = c_max_y - c_min_y
        z_cut_low = (c_min_z + min_plate_z) + 0.25 * (c_max_z - c_min_z)
        z_cut_high = (c_min_z + min_plate_z) + 0.75 * (c_max_z - c_min_z)

        bot_pts = [
            support_objs[idx].matrix_world @ v.co
            for idx in comp
            for v in support_objs[idx].data.vertices
            if (support_objs[idx].matrix_world @ v.co).z <= z_cut_low
        ]
        top_pts = [
            support_objs[idx].matrix_world @ v.co
            for idx in comp
            for v in support_objs[idx].data.vertices
            if (support_objs[idx].matrix_world @ v.co).z >= z_cut_high
        ]

        is_v_fan = False
        if bot_pts and top_pts:
            bot_span = max(
                max(p.x for p in bot_pts) - min(p.x for p in bot_pts),
                max(p.y for p in bot_pts) - min(p.y for p in bot_pts),
            )
            top_span = max(
                max(p.x for p in top_pts) - min(p.x for p in top_pts),
                max(p.y for p in top_pts) - min(p.y for p in top_pts),
            )
            is_v_fan = bot_span < 2.6 and top_span > (bot_span * 1.3)

        is_lone_pin = max(span_x, span_y) < 1.8

        if is_v_fan or is_lone_pin:
            cx = (c_min_x + c_max_x) / 2.0
            cy = (c_min_y + c_max_y) / 2.0
            kind = "V-fan" if is_v_fan else "lone-pin"
            warnings_out.append(
                f"{kind} at X={cx:.1f}, Y={cy:.1f}, Z={c_min_z:.1f}..{c_max_z:.1f} mm ({span_x:.1f}x{span_y:.1f} mm)"
            )
            if extra_thicken_mm > 0:
                for idx in comp:
                    obj = support_objs[idx]
                    bpy.ops.object.select_all(action="DESELECT")
                    obj.select_set(True)
                    bpy.context.view_layer.objects.active = obj
                    mod = obj.modifiers.new(name="ReinforceNub", type="DISPLACE")
                    mod.strength = extra_thicken_mm
                    mod.mid_level = 0.0
                    bpy.ops.object.modifier_apply(modifier=mod.name)

    return warnings_out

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

    print("[Blender] Separating loose parts...")
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.separate(type="LOOSE")
    bpy.ops.object.mode_set(mode="OBJECT")

    loose_parts = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    print(f"[Blender] Found {len(loose_parts)} loose mesh islands.")

    loose_parts.sort(key=lambda o: len(o.data.vertices), reverse=True)
    mini_obj = loose_parts[0]
    support_objs = loose_parts[1:]

    if not support_objs:
        print("[Blender] Warning: Only 1 mesh island found. Creating placeholder.")
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=0.01)
        empty_mesh = bpy.data.meshes.new("EmptySupportsMesh")
        bm.to_mesh(empty_mesh)
        bm.free()
        supports_obj = bpy.data.objects.new("Supports", empty_mesh)
        bpy.context.collection.objects.link(supports_obj)
        support_objs = [supports_obj]
    else:
        for w in _find_and_reinforce_risky_nubs(support_objs, extra_thicken_mm=0.25):
            print(f"R2FDM_WARN:{w}")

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

    print("[Blender] Adding build-plate level cube to miniature...")
    sup_min, _ = _world_bounds(supports_obj)
    mini_min, _ = _world_bounds(mini_obj)
    plate_z = min(sup_min[2], mini_min[2])
    level_cube = create_level_cube(mini_obj, min_plate_z=plate_z)

    bpy.ops.object.select_all(action="DESELECT")
    mini_obj.select_set(True)
    level_cube.select_set(True)
    bpy.context.view_layer.objects.active = mini_obj
    bpy.ops.object.join()
    mini_obj.name = "Miniature"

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
