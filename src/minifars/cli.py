from __future__ import annotations
import argparse
import shutil
import subprocess
from pathlib import Path

from .auto import auto_bundle
from .bundles import make_bundle
from .runner import run_bundle
from .checks import latest_run_dir, check_run
from .utils import load_yaml

def _run_codex(prompt_path: Path, repo_root: Path, full_auto: bool = True) -> None:
    """
    Run Codex CLI non-interactively on the prompt file.

    This eliminates copy/paste into the Codex app. Codex will edit the repo directly.
    """
    if shutil.which("codex") is None:
        raise SystemExit(
            "codex CLI not found on PATH. Install Codex CLI and authenticate, then retry."
        )

    prompt = prompt_path.read_text(encoding="utf-8")

    # Recommended: run from repo root so relative paths in prompt match.
    cmd = ["codex", "exec"]
    if full_auto:
        cmd.append("--full-auto")

    # Many Codex CLIs accept prompt via stdin; if yours requires an arg, adjust here.
    p = subprocess.run(
        cmd,
        input=prompt.encode("utf-8"),
        cwd=str(repo_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if p.returncode != 0:
        raise SystemExit(
            "codex exec failed.\n\nSTDOUT:\n"
            + p.stdout.decode("utf-8", errors="replace")
            + "\n\nSTDERR:\n"
            + p.stderr.decode("utf-8", errors="replace")
        )

def main():
    ap = argparse.ArgumentParser(prog="mini-fars")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ap_a = sub.add_parser("auto", help="Run Codex+verification milestones automatically (writes codex logs under runs/<idea>_auto_*/).")
    ap_a.add_argument("--bundle", required=True)
    ap_a.add_argument("--retries", type=int, default=2)
    ap_a.set_defaults(cmd="auto")

    ap_b = sub.add_parser("bundle", help="Generate bundles/<id>/prompt.md; default next step is `mini-fars auto`.")
    ap_b.add_argument("--idea", required=True)
    ap_b.set_defaults(cmd="bundle")

    ap_x = sub.add_parser("codex", help="Run Codex CLI non-interactively on bundles/<id>/prompt.md")
    ap_x.add_argument("--bundle", required=True)
    ap_x.add_argument("--no-full-auto", action="store_true", help="Disable --full-auto")
    ap_x.set_defaults(cmd="codex")

    ap_r = sub.add_parser("run", help="Run the experiment for a given bundle (executes plan.run.command).")
    ap_r.add_argument("--bundle", required=True)
    ap_r.set_defaults(cmd="run")

    ap_c = sub.add_parser("check", help="Check latest run outputs for completeness using plan.artifacts.")
    ap_c.add_argument("--bundle", required=True)
    ap_c.set_defaults(cmd="check")

    args = ap.parse_args()
    repo_root = Path.cwd()

    if args.cmd == "bundle":
        bdir = make_bundle(repo_root, idea_path=Path(args.idea), bundles_root=repo_root / "bundles")
        print(f"Bundle created: {bdir}")
        print(f"Run Auto (recommended): mini-fars auto --bundle {bdir}")
        print(f"Manual fallback: mini-fars codex --bundle {bdir}")
        return

    bdir = Path(args.bundle)
    if not bdir.is_absolute():
        bdir = repo_root / bdir

    if args.cmd == "auto":
        run_dir = auto_bundle(repo_root, bdir, max_retries_per_milestone=args.retries)
        print(f"AUTO complete. Logs: {run_dir}")
        return

    if args.cmd == "codex":
        prompt_path = bdir / "prompt.md"
        if not prompt_path.exists():
            raise SystemExit(f"Missing prompt: {prompt_path}")
        _run_codex(prompt_path=prompt_path, repo_root=repo_root, full_auto=not args.no_full_auto)
        print("Codex completed repo edits.")
        print(f"Expected plan: {bdir/'plan.generated.yaml'}")
        return

    if args.cmd == "run":
        run_bundle(repo_root, bdir)
        print("Run complete. See runs/ for grouped run outputs and logs.")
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
