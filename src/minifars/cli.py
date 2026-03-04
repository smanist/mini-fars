from __future__ import annotations
import argparse
import subprocess
import sys
from pathlib import Path

from .local_planner import autogen_plan
from .bundles import make_bundle_dir, write_meta
from .prompt_bundle import build_prompt
from .patch import apply_patch
from .utils import load_yaml

def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def cmd_bundle(args) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    bundles_root = repo_root / "bundles"
    bundles_root.mkdir(parents=True, exist_ok=True)

    idea_path = Path(args.idea)
    idea_text = _read(idea_path)

    bdir = make_bundle_dir(repo_root, bundles_root)
    bundle_id = bdir.name

    plan_path = bdir / "plan.generated.yaml"
    autogen_plan(repo_root / "configs" / "plan.template.yaml", plan_path, idea_text)
    plan_text = _read(plan_path)

    prompt_text = build_prompt(repo_root, idea_text=idea_text, plan_text=plan_text, bundle_id=bundle_id)
    (bdir / "prompt.md").write_text(prompt_text + "\n", encoding="utf-8")

    write_meta(bdir, {
        "bundle_id": bundle_id,
        "idea_path": str(idea_path),
        "plan_path": str(plan_path.relative_to(repo_root)),
        "prompt_path": str((bdir / "prompt.md").relative_to(repo_root)),
    })

    print(f"Bundle created: {bdir}")
    print(f"Paste into ChatGPT (Codex): {bdir/'prompt.md'}")
    print(f"Save Codex diff to: {bdir/'patch.diff'}")

def cmd_apply(args) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    bdir = Path(args.bundle)
    if not bdir.is_absolute():
        bdir = repo_root / bdir
    patch_path = bdir / "patch.diff"
    if args.patch:
        patch_path = Path(args.patch)
        if not patch_path.is_absolute():
            patch_path = repo_root / patch_path
    diff = patch_path.read_text(encoding="utf-8")
    apply_patch(diff, repo_root)
    print(f"Applied patch: {patch_path}")

def cmd_run(args) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    bdir = Path(args.bundle)
    if not bdir.is_absolute():
        bdir = repo_root / bdir
    plan_path = bdir / "plan.generated.yaml"
    plan = load_yaml(plan_path)

    timeout_sec = int(float(plan["run"]["walltime_minutes"]) * 60 + 10)

    cmd = [sys.executable, "-m", "minifars_exp.run", "--config", str(plan_path)]
    subprocess.run(cmd, cwd=str(repo_root), check=True, timeout=timeout_sec)
    print("Run complete. See runs/<run_id>/")

def main():
    ap = argparse.ArgumentParser(prog="mini-fars")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ap_b = sub.add_parser("bundle", help="Generate a prompt bundle under bundles/<id>/ (auto plan).")
    ap_b.add_argument("--idea", required=True, help="Path to idea markdown.")
    ap_b.set_defaults(func=cmd_bundle)

    ap_a = sub.add_parser("apply", help="Apply bundles/<id>/patch.diff to the repo (git apply).")
    ap_a.add_argument("--bundle", required=True, help="Bundle directory (e.g., bundles/<id>).")
    ap_a.add_argument("--patch", default=None, help="Optional explicit patch path.")
    ap_a.set_defaults(func=cmd_apply)

    ap_r = sub.add_parser("run", help="Run the generated experiment: python -m minifars_exp.run --config bundles/<id>/plan.generated.yaml")
    ap_r.add_argument("--bundle", required=True, help="Bundle directory (e.g., bundles/<id>).")
    ap_r.set_defaults(func=cmd_run)

    args = ap.parse_args()
    args.func(args)

if __name__ == "__main__":
    main()
