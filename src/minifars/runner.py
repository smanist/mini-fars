from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from .utils import (
    RUN_META_FILENAME,
    bundle_id_from_bundle_dir,
    diff_file_snapshots,
    idea_slug_from_bundle,
    load_bundle_meta,
    load_yaml,
    now_id,
    readonly_targets_from_bundle_meta,
    snapshot_readonly_targets,
    validate_readonly_targets,
)

def _ensure_dir(path: Path, fallback: Path) -> Path:
    """
    Best-effort directory creation with fallback.
    """
    for candidate in (path, fallback):
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except Exception:
            continue
    return fallback


def _build_run_env(repo_root: Path, env_map: dict | None) -> dict[str, str]:
    env = {k: str(v) for k, v in os.environ.items()}
    if isinstance(env_map, dict):
        env.update({k: str(v) for k, v in env_map.items()})

    cache_root = Path(tempfile.gettempdir()) / "mini-fars-cache"
    cache_root = _ensure_dir(cache_root, repo_root / ".mini-fars-cache")

    default_xdg = cache_root / "xdg-cache"
    xdg = Path(env.get("XDG_CACHE_HOME", str(default_xdg)))
    xdg = _ensure_dir(xdg, default_xdg)
    env["XDG_CACHE_HOME"] = str(xdg)

    # Fontconfig generally uses XDG_CACHE_HOME/fontconfig.
    _ensure_dir(xdg / "fontconfig", default_xdg / "fontconfig")

    default_mpl = cache_root / "matplotlib"
    mpl = Path(env.get("MPLCONFIGDIR", str(default_mpl)))
    mpl = _ensure_dir(mpl, default_mpl)
    env["MPLCONFIGDIR"] = str(mpl)

    return env


def _font_cache_ready(mplconfigdir: Path) -> bool:
    return any(mplconfigdir.glob("fontlist-*.json"))


def _prewarm_matplotlib_cache(env: dict[str, str], cwd_path: Path) -> bool:
    """
    Build matplotlib/font cache once so experiment logs stay clean.
    Returns True when warmup succeeded (or cache already existed), False otherwise.
    """
    mpl_raw = env.get("MPLCONFIGDIR")
    if not mpl_raw:
        return False

    mpl_dir = Path(mpl_raw)
    if _font_cache_ready(mpl_dir):
        return True

    warmup_cmd = [
        sys.executable,
        "-c",
        "import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt; plt.figure(); plt.close()",
    ]
    try:
        p = subprocess.run(
            warmup_cmd,
            cwd=str(cwd_path),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
        )
    except Exception:
        return False
    return p.returncode == 0


def _path_for_meta(path: Path, repo_root: Path) -> str:
    try:
        return str(path.resolve().relative_to(repo_root.resolve()).as_posix())
    except Exception:
        return str(path.resolve())


def _list_dir_names(path: Path) -> set[str]:
    try:
        return {p.name for p in path.iterdir() if p.is_dir()}
    except Exception:
        return set()


def _detect_new_run_dir(runs_dir: Path, before_names: set[str], idea_slug: str) -> Path | None:
    after_dirs = [p for p in runs_dir.iterdir() if p.is_dir()]
    new_dirs = [p for p in after_dirs if p.name not in before_names]
    if len(new_dirs) == 1:
        return new_dirs[0]
    if len(new_dirs) > 1:
        return max(new_dirs, key=lambda p: (p.stat().st_mtime, p.name))

    prefixed = [p for p in after_dirs if p.name.startswith(f"{idea_slug}_run_")]
    if not prefixed:
        return None
    return max(prefixed, key=lambda p: (p.stat().st_mtime, p.name))


def _write_run_meta(run_dir: Path, bundle_dir: Path, repo_root: Path) -> None:
    bundle_meta = load_bundle_meta(bundle_dir)
    payload = {
        "bundle_id": bundle_id_from_bundle_dir(bundle_dir),
        "bundle_dir": _path_for_meta(bundle_dir, repo_root),
        "idea_slug": str(bundle_meta.get("idea_slug", "")).strip() or idea_slug_from_bundle(bundle_dir, repo_root=repo_root),
    }
    run_meta_path = run_dir / RUN_META_FILENAME
    run_meta_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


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

    expected = int(run.get("expected_exit_code", 0))

    workdir = run.get("workdir", None)
    cwd_path = repo_root if not workdir else (repo_root / workdir)
    cwd = str(cwd_path)

    env_map = run.get("env", None)
    env = _build_run_env(repo_root=repo_root, env_map=env_map if isinstance(env_map, dict) else None)
    warmed = _prewarm_matplotlib_cache(env=env, cwd_path=cwd_path)

    timeout_sec = int(wall * 60 + 10)

    # Create a run log in runs/ so failures are debuggable.
    runs_dir = repo_root / plan.get("artifacts", {}).get("runs_dir", "runs")
    runs_dir.mkdir(parents=True, exist_ok=True)
    idea_slug = idea_slug_from_bundle(bundle_dir=bundle_dir, repo_root=repo_root, default="idea")
    before_run_dirs = _list_dir_names(runs_dir)
    runner_log = runs_dir / f"{idea_slug}_runner_{now_id()}.log"
    readonly_targets = readonly_targets_from_bundle_meta(bundle_dir=bundle_dir, repo_root=repo_root)
    validate_readonly_targets(readonly_targets)
    parent_snapshot_before = snapshot_readonly_targets(readonly_targets) if readonly_targets else {}

    print("=" * 80)
    print("mini-fars run")
    print(f"plan:      {plan_path}")
    print(f"cwd:       {cwd_path.resolve()}")
    print(f"walltime:  {wall} min  (timeout={timeout_sec}s)")
    print(f"expected:  exit_code={expected}")
    print(f"command:   {cmd}")
    print(f"MPLCONFIGDIR:   {env.get('MPLCONFIGDIR')}")
    print(f"XDG_CACHE_HOME: {env.get('XDG_CACHE_HOME')}")
    print(f"matplotlib cache warm: {warmed}")
    print(f"log:       {runner_log.resolve()}")
    print("=" * 80)

    # Stream output to terminal and also write to file.
    with open(runner_log, "w", encoding="utf-8") as f:
        f.write(f"plan: {plan_path}\n")
        f.write(f"cwd: {cwd_path.resolve()}\n")
        f.write(f"walltime_minutes: {wall}\n")
        f.write(f"timeout_sec: {timeout_sec}\n")
        f.write(f"expected_exit_code: {expected}\n")
        f.write(f"command: {cmd}\n")
        f.write(f"MPLCONFIGDIR: {env.get('MPLCONFIGDIR')}\n")
        f.write(f"XDG_CACHE_HOME: {env.get('XDG_CACHE_HOME')}\n")
        f.write(f"matplotlib_cache_warm: {warmed}\n")
        f.write("=" * 80 + "\n\n")
        f.flush()

        p = subprocess.Popen(
            cmd,
            cwd=cwd,
            shell=True,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

        try:
            assert p.stdout is not None
            for line in p.stdout:
                print(line, end="")
                f.write(line)
            rc = p.wait(timeout=timeout_sec)
        except subprocess.TimeoutExpired:
            p.kill()
            f.write("\n[TIMEOUT] Process exceeded timeout.\n")
            raise RuntimeError(f"Command timed out after {timeout_sec}s (see {runner_log})")
        finally:
            f.flush()

    if readonly_targets:
        parent_snapshot_after = snapshot_readonly_targets(readonly_targets)
        parent_changes = diff_file_snapshots(parent_snapshot_before, parent_snapshot_after)
        if parent_changes:
            preview = "; ".join(parent_changes[:8])
            raise RuntimeError(
                "Read-only resources were modified (read-only violation). "
                + f"Targets: {', '.join(str(p) for p in readonly_targets)}. Changes: {preview}"
            )

    new_run_dir = _detect_new_run_dir(runs_dir=runs_dir, before_names=before_run_dirs, idea_slug=idea_slug)
    if new_run_dir is not None:
        _write_run_meta(new_run_dir, bundle_dir=bundle_dir, repo_root=repo_root)

    if rc != expected:
        raise RuntimeError(
            f"Command returned {rc}, expected {expected}. See log: {runner_log}"
        )
