import sys
from pathlib import Path
import config
from blueprint_auto import BlueprintSession
from main import run_blender, build_3mf

# Blueprint Studio rotation mapping (verified visually in Bambu Studio):
#   X = +20.0° -> leans head backward toward +Y (away from front viewport / face-up for South-facing minis)
#   X = -20.0° -> leans head forward toward -Y (toward front viewport / face-down for South-facing minis)
#   Y = +20.0° -> leans head right (+X)
#   Y = -20.0° -> leans head left (-X)
ORIENTATION_ANGLES = {
    "Flat": (0.0, 0.0),
    "SW": (14.1, -14.1),
    "SE": (14.1, 14.1),
    "S": (20.0, 0.0),
    "W": (0.0, -20.0),
    "E": (0.0, 20.0),
    "NW": (-14.1, -14.1),
    "NE": (-14.1, 14.1),
    "N": (-20.0, 0.0),
}

# All 9 orientations tested in a clean, predictable sequence
ALL_ORIENTATIONS = ["Flat", "SW", "SE", "S", "W", "E", "NW", "NE", "N"]

# Tie-breaker priority (lower number wins ties):
# 1. Backward/away-from-viewport diagonals (SW, SE)
# 2. Backward/away-from-viewport cardinal (S)
# 3. Sideways cardinals (W, E)
# 4. Forward/toward-viewport diagonals & cardinal (NW, NE, N)
# 5. Flat (also receives a +3 effective warning penalty)
TIEBREAKER_RANK = {
    "SW": 1,
    "SE": 2,
    "S": 3,
    "W": 4,
    "E": 5,
    "NW": 6,
    "NE": 7,
    "N": 8,
    "Flat": 9,
}

def _effective_warnings(label: str, warnings_list: list[str]) -> int:
    return len(warnings_list) + (3 if label == "Flat" else 0)

def _eval_orientation(
    session: BlueprintSession,
    raw_stl: Path,
    label: str,
    sweep_out_dir: Path,
    results: list[tuple[str, float, float, list[str], Path]],
) -> list[str]:
    tx, ty = ORIENTATION_ANGLES[label]
    variant_stem = f"{raw_stl.stem}_{label}"
    supported_stl = config.TEMP_DIR / f"{variant_stem}_supported.stl"
    final_3mf = sweep_out_dir / f"{variant_stem}.3mf"

    print(f"\n=== [{label}] Testing X={tx}°, Y={ty}° ===")
    session.generate_for_angle(supported_stl, tilt_x_deg=tx, tilt_y_deg=ty)
    warnings_list = run_blender(supported_stl, config.PROCESSED_DIR)
    build_3mf(variant_stem, config.PROCESSED_DIR, final_3mf)

    results.append((label, tx, ty, warnings_list, final_3mf))
    print(f"[{label}] Risky floating supports: {len(warnings_list)}")
    for w in warnings_list:
        print(f"   - {w}")
    return warnings_list

def run_sweep(raw_stl: Path) -> tuple[Path, list[str]]:
    """Run a full 9-orientation single-session sweep and pick the lowest-risk, best-oriented 3MF."""
    if not raw_stl.exists():
        raise FileNotFoundError(f"Input STL not found: {raw_stl}")

    print(f"Running full 9-orientation sweep for {raw_stl.name}: {ALL_ORIENTATIONS}")

    sweep_out_dir = config.OUTPUT_DIR / f"sweep_{raw_stl.stem}"
    sweep_out_dir.mkdir(parents=True, exist_ok=True)

    results: list[tuple[str, float, float, list[str], Path]] = []

    with BlueprintSession(raw_stl) as session:
        for label in ALL_ORIENTATIONS:
            _eval_orientation(session, raw_stl, label, sweep_out_dir, results)

    print("\n" + "=" * 68)
    print(f"FULL 9-ORIENTATION SWEEP SUMMARY FOR {raw_stl.name}")
    print("=" * 68)
    ranked = sorted(
        results,
        key=lambda r: (_effective_warnings(r[0], r[3]), TIEBREAKER_RANK[r[0]]),
    )
    for label, tx, ty, w_list, out_path in ranked:
        note = " (+3 flat penalty)" if label == "Flat" else ""
        print(
            f"{label:<5} (X={tx:>5.1f}°, Y={ty:>5.1f}°) [tie-rank {TIEBREAKER_RANK[label]}] "
            f"-> {len(w_list)} warning(s){note} | {out_path.name}"
        )

    winner_label, _, _, winner_warnings, best_3mf = ranked[0]
    print(f"\nWinner: {winner_label} -> {best_3mf}")
    return best_3mf, winner_warnings

if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else (config.INPUT_DIR / "OrcSpearSargeFigure.stl")
    run_sweep(target)

