import sys
from pathlib import Path
import config
from blueprint_auto import BlueprintSession
from main import run_blender, build_3mf

ORIENTATION_ANGLES = {
    "Flat": (0.0, 0.0),
    "N": (-20.0, 0.0),
    "NW": (-14.1, -14.1),
    "W": (0.0, -20.0),
    "SW": (14.1, -14.1),
    "S": (20.0, 0.0),
    "SE": (14.1, 14.1),
    "E": (0.0, 20.0),
    "NE": (-14.1, 14.1),
}

CARDINALS = ["N", "S", "W", "E"]

CARDINAL_DIAGONALS = {
    "N": ["NW", "NE"],
    "S": ["SW", "SE"],
    "W": ["NW", "SW"],
    "E": ["NE", "SE"],
}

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
    """Run single-session adaptive orientation sweep and return (winning_3mf, winning_warnings)."""
    if not raw_stl.exists():
        raise FileNotFoundError(f"Input STL not found: {raw_stl}")

    print(f"Stage 1: Testing Flat + all 4 cardinals {CARDINALS}")

    sweep_out_dir = config.OUTPUT_DIR / f"sweep_{raw_stl.stem}"
    sweep_out_dir.mkdir(parents=True, exist_ok=True)

    results: list[tuple[str, float, float, list[str], Path]] = []
    cardinal_scores: dict[str, int] = {}

    with BlueprintSession(raw_stl) as session:
        # Stage 1: Flat + all 4 cardinals (immediate early exit on 0 warnings)
        for label in ["Flat"] + CARDINALS:
            w_list = _eval_orientation(session, raw_stl, label, sweep_out_dir, results)
            if label != "Flat":
                cardinal_scores[label] = len(w_list)
            if len(w_list) == 0:
                print(f"\nEarly exit: [{label}] achieved 0 risky floating supports!")
                break
        else:
            # Stage 2: Test the 2 diagonals flanking the best-scoring cardinal(s)
            best_cardinal_score = min(cardinal_scores.values())
            top_cardinals = [c for c, score in cardinal_scores.items() if score == best_cardinal_score]
            diag_candidates: list[str] = []
            for c in top_cardinals:
                for d in CARDINAL_DIAGONALS[c]:
                    if d not in diag_candidates:
                        diag_candidates.append(d)

            print(f"\nStage 2: Top cardinal(s) {top_cardinals} ({best_cardinal_score} warnings) -> testing {diag_candidates}")
            for diag_label in diag_candidates:
                w_list = _eval_orientation(session, raw_stl, diag_label, sweep_out_dir, results)
                if len(w_list) == 0:
                    print(f"\nEarly exit: [{diag_label}] achieved 0 risky floating supports!")
                    break

    print("\n" + "=" * 60)
    print(f"SINGLE-SESSION SWEEP SUMMARY FOR {raw_stl.name} ({len(results)} runs)")
    print("=" * 60)
    ranked = sorted(results, key=lambda r: len(r[3]))
    for label, tx, ty, w_list, out_path in ranked:
        print(f"{label:<5} (X={tx:>5.1f}°, Y={ty:>5.1f}°) -> {len(w_list)} warning(s) | {out_path.name}")

    winner_label, _, _, winner_warnings, best_3mf = ranked[0]
    print(f"\nWinner: {winner_label} -> {best_3mf}")
    return best_3mf, winner_warnings

if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else (config.INPUT_DIR / "OrcSpearSargeFigure.stl")
    run_sweep(target)
