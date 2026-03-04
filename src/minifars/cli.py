from __future__ import annotations
import argparse
from pathlib import Path

from .bundles import make_bundle
from .runner import run_bundle
from .checks import latest_run_dir, check_run
from .utils import load_yaml

def main():
    ap = argparse.ArgumentParser(prog="mini-fars")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ap_b = sub.add_parser("bundle", help="Generate bundles/<id>/prompt.md for local Codex (plan+build).")
    ap_b.add_argument("--idea", required=True)
    ap_b.set_defaults(cmd="bundle")

    ap_r = sub.add_parser("run", help="Run the experiment for a given bundle (executes plan.run.command).")
    ap_r.add_argument("--bundle", required=True)
    ap_r.set_defaults(cmd="run")

    ap_c = sub.add_parser("check", help="Check latest run outputs for completeness using plan.artifacts.")
    ap_c.add_argument("--bundle", required=True)
    ap_c.set_defaults(cmd="check")

    args = ap.parse_args()
    repo_root = Path(__file__).resolve().parents[3]

    if args.cmd == "bundle":
        bdir = make_bundle(repo_root, idea_path=Path(args.idea), bundles_root=repo_root / "bundles")
        print(f"Bundle created: {bdir}")
        print(f"Paste into local Codex (plan mode first): {bdir/'prompt.md'}")
        print(f"Codex must create: {bdir/'plan.generated.yaml'}")
        return

    bdir = Path(args.bundle)
    if not bdir.is_absolute():
        bdir = repo_root / bdir

    if args.cmd == "run":
        run_bundle(repo_root, bdir)
        print("Run complete. See runs/<run_id>/")
        return

    if args.cmd == "check":
        plan_path = bdir / "plan.generated.yaml"
        plan = load_yaml(plan_path)
        artifacts = plan.get("artifacts", {})
        required = list(artifacts.get("required_files", ["metrics.json", "report.md"]))
        optional = list(artifacts.get("optional_globs", ["figures/*.png"]))
        run_dir = latest_run_dir(repo_root / "runs")
        if run_dir is None:
            raise SystemExit("No runs/ directory found.")
        problems = check_run(run_dir, required_files=required, optional_globs=optional)
        if problems:
            print("CHECK FAILED:")
            for p in problems:
                print(" - " + p)
            raise SystemExit(2)
        print(f"CHECK OK: {run_dir}")
        return

if __name__ == "__main__":
    main()
