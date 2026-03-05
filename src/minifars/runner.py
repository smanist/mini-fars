from __future__ import annotations
import subprocess
from pathlib import Path

from .utils import load_yaml

def run_bundle(repo_root: Path, bundle_dir: Path) -> None:
    plan_path = bundle_dir / "plan.generated.yaml"
    if not plan_path.exists():
        raise FileNotFoundError(f"Missing plan file: {plan_path}. Did Codex create it?")
    plan = load_yaml(plan_path)

    run = plan.get("run", {})
    wall = int(run.get("walltime_minutes", 2))
    cmd = run.get("command", None)
    if not cmd or not isinstance(cmd, str):
        raise ValueError("plan.run.command must be a non-empty string shell command.")

    workdir = run.get("workdir", None)
    cwd = str(repo_root if not workdir else (repo_root / workdir))

    env = None
    env_map = run.get("env", None)
    if isinstance(env_map, dict):
        import os
        env = {**os.environ, **{k: str(v) for k, v in env_map.items()}}

    timeout_sec = int(wall * 60 + 10)
    p = subprocess.run(cmd, cwd=cwd, shell=True, timeout=timeout_sec, env=env)

    expected = int(run.get("expected_exit_code", 0))
    if p.returncode != expected:
        raise RuntimeError(
            f"Command returned {p.returncode}, expected {expected}"
        )