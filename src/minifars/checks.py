from __future__ import annotations
from pathlib import Path
import json

def latest_run_dir(runs_root: Path) -> Path | None:
    if not runs_root.exists():
        return None
    dirs = [p for p in runs_root.iterdir() if p.is_dir()]
    if not dirs:
        return None
    return sorted(dirs)[-1]

def check_run(run_dir: Path, required_files: list[str], optional_globs: list[str]) -> list[str]:
    problems = []
    for f in required_files:
        if not (run_dir / f).exists():
            problems.append(f"Missing file: {f}")
    mpath = run_dir / "metrics.json"
    if mpath.exists():
        try:
            _ = json.loads(mpath.read_text(encoding="utf-8"))
        except Exception as e:
            problems.append(f"Failed to parse metrics.json: {e!r}")
    # optional globs are not enforced
    _ = optional_globs
    return problems
