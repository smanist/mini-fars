from __future__ import annotations
from pathlib import Path
import json


def _mtime_or_zero(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except Exception:
        return 0.0


def latest_run_dir(runs_root: Path) -> Path | None:
    if not runs_root.exists():
        return None
    dirs = [p for p in runs_root.iterdir() if p.is_dir()]
    if not dirs:
        return None
    return max(dirs, key=lambda p: (_mtime_or_zero(p), p.name))

def check_run(run_dir: Path, required_files: list[str], optional_globs: list[str]) -> list[str]:
    problems = []

    for f in required_files:
        if not (run_dir / f).exists():
            problems.append(f"Missing file: {f}")

    mpath = run_dir / "metrics.json"
    if not mpath.exists():
        problems.append("metrics.json missing")
        return problems

    try:
        metrics = json.loads(mpath.read_text(encoding="utf-8"))
    except Exception as e:
        problems.append(f"Failed to parse metrics.json: {e!r}")
        return problems

    # Must be dictionary
    if not isinstance(metrics, dict):
        problems.append("metrics.json must contain a JSON object")

    # Must contain at least one numeric metric
    numeric_keys = [
        k for k, v in metrics.items()
        if isinstance(v, (int, float))
    ]

    if not numeric_keys:
        problems.append("metrics.json must contain at least one numeric metric")

    # Optional sanity check
    if len(metrics) == 0:
        problems.append("metrics.json cannot be empty")

    return problems
