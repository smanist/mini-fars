from __future__ import annotations
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .auto import auto_bundle
from .bundles import make_bundle
from .runner import run_bundle
from .checks import latest_run_dir, check_run
from .utils import (
    diff_file_snapshots,
    load_yaml,
    readonly_targets_from_bundle_meta,
    resolve_path_maybe_relative,
    snapshot_readonly_targets,
    validate_readonly_targets,
)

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


def _run_checked(cmd: list[str], cwd: Path) -> None:
    p = subprocess.run(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if p.returncode == 0:
        return
    raise SystemExit(
        "Command failed.\n"
        + f"CMD: {' '.join(cmd)}\n\n"
        + "STDOUT:\n"
        + p.stdout.decode("utf-8", errors="replace")
        + "\n\nSTDERR:\n"
        + p.stderr.decode("utf-8", errors="replace")
    )


def _venv_python_path(repo_root: Path) -> Path:
    if os.name == "nt":
        return repo_root / ".venv" / "Scripts" / "python.exe"
    return repo_root / ".venv" / "bin" / "python"


def _activation_hint(repo_root: Path) -> str:
    if os.name == "nt":
        return f"{repo_root / '.venv' / 'Scripts' / 'activate'}"
    return f"source {repo_root / '.venv' / 'bin' / 'activate'}"


def _ensure_gitignore_entries(gitignore_path: Path, entries: list[str]) -> list[str]:
    if gitignore_path.exists():
        lines = gitignore_path.read_text(encoding="utf-8").splitlines()
    else:
        lines = []

    existing = {line.strip() for line in lines if line.strip()}
    added: list[str] = []
    for entry in entries:
        token = entry.strip()
        if not token or token in existing:
            continue
        lines.append(token)
        existing.add(token)
        added.append(token)

    if not gitignore_path.exists() or added:
        text = "\n".join(lines).rstrip() + "\n"
        gitignore_path.write_text(text, encoding="utf-8")
    return added


def init_target_repo(repo_root: Path) -> None:
    actions: list[str] = []

    git_dir = repo_root / ".git"
    if git_dir.exists() and git_dir.is_dir():
        actions.append("git: already initialized")
    else:
        _run_checked(["git", "init"], cwd=repo_root)
        actions.append("git: initialized")

    venv_dir = repo_root / ".venv"
    if venv_dir.exists() and venv_dir.is_dir():
        actions.append(".venv: already exists")
    else:
        _run_checked([sys.executable, "-m", "venv", str(venv_dir)], cwd=repo_root)
        actions.append(".venv: created")

    venv_python = _venv_python_path(repo_root)
    if not venv_python.exists():
        raise SystemExit(f"Virtual environment python not found: {venv_python}")

    p = subprocess.run(
        [str(venv_python), "-c", "import matplotlib; print(matplotlib.__version__)"],
        cwd=str(repo_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if p.returncode == 0:
        actions.append("matplotlib: already installed")
    else:
        _run_checked([str(venv_python), "-m", "pip", "install", "matplotlib"], cwd=repo_root)
        actions.append("matplotlib: installed")

    _run_checked(
        [
            str(venv_python),
            "-c",
            "import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt; plt.figure(); plt.close()",
        ],
        cwd=repo_root,
    )
    actions.append("matplotlib cache: warmed")

    added = _ensure_gitignore_entries(
        repo_root / ".gitignore",
        [".venv/", "runs/", "bundles/"],
    )
    if added:
        actions.append(".gitignore: added " + ", ".join(added))
    else:
        actions.append(".gitignore: already up to date")

    print("mini-fars init complete")
    for item in actions:
        print(f"- {item}")
    print("Activation hint:")
    print(f"- {_activation_hint(repo_root)}")


def _run_codex_guarded(
    prompt_path: Path,
    repo_root: Path,
    bundle_dir: Path,
    full_auto: bool = True,
) -> None:
    readonly_targets = readonly_targets_from_bundle_meta(bundle_dir=bundle_dir, repo_root=repo_root)
    validate_readonly_targets(readonly_targets)
    before = snapshot_readonly_targets(readonly_targets) if readonly_targets else {}
    _run_codex(prompt_path=prompt_path, repo_root=repo_root, full_auto=full_auto)
    if readonly_targets:
        after = snapshot_readonly_targets(readonly_targets)
        changes = diff_file_snapshots(before, after)
        if changes:
            preview = "; ".join(changes[:8])
            raise RuntimeError(
                "Read-only resources were modified during `mini-fars codex`. "
                + f"Targets: {', '.join(str(p) for p in readonly_targets)}. Changes: {preview}"
            )

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="mini-fars")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ap_i = sub.add_parser("init", help="Initialize target repo for mini-fars (git, .venv, matplotlib, .gitignore).")
    ap_i.add_argument("--repo", default=".", help="Target repository root (default: current directory).")
    ap_i.set_defaults(cmd="init")

    ap_a = sub.add_parser("auto", help="Run Codex+verification milestones automatically (writes codex logs under runs/<idea>_auto_*/).")
    ap_a.add_argument("--repo", default=".", help="Target repository root (default: current directory).")
    ap_a.add_argument("--bundle", required=True)
    ap_a.add_argument("--retries", type=int, default=2)
    ap_a.set_defaults(cmd="auto")

    ap_b = sub.add_parser(
        "bundle",
        help="Generate bundles/<id>/prompt.md from --idea, or create extension bundles via --extend/--from-bundle.",
    )
    group = ap_b.add_mutually_exclusive_group(required=True)
    group.add_argument("--idea", help="Create a root bundle from an idea file.")
    group.add_argument("--extend", help="Create an extension bundle from a new idea file.")
    ap_b.add_argument("--repo", default=".", help="Target repository root (default: current directory).")
    ap_b.add_argument("--from-bundle", help="Parent bundle path (required with --extend).")
    ap_b.add_argument("--from-run", help="Optional parent run path override (used with --extend).")
    ap_b.add_argument(
        "--impl-root",
        default=".",
        help="Implementation root relative to target repo (default: repo root).",
    )
    ap_b.set_defaults(cmd="bundle")

    ap_x = sub.add_parser("codex", help="Run Codex CLI non-interactively on bundles/<id>/prompt.md")
    ap_x.add_argument("--repo", default=".", help="Target repository root (default: current directory).")
    ap_x.add_argument("--bundle", required=True)
    ap_x.add_argument("--no-full-auto", action="store_true", help="Disable --full-auto")
    ap_x.set_defaults(cmd="codex")

    ap_r = sub.add_parser("run", help="Run the experiment for a given bundle (executes plan.run.command).")
    ap_r.add_argument("--repo", default=".", help="Target repository root (default: current directory).")
    ap_r.add_argument("--bundle", required=True)
    ap_r.set_defaults(cmd="run")

    ap_c = sub.add_parser("check", help="Check latest run outputs for completeness using plan.artifacts.")
    ap_c.add_argument("--repo", default=".", help="Target repository root (default: current directory).")
    ap_c.add_argument("--bundle", required=True)
    ap_c.set_defaults(cmd="check")
    return ap


def resolve_bundle_request(args: argparse.Namespace, repo_root: Path) -> tuple[Path, Path | None, Path | None, Path]:
    if args.extend and not args.from_bundle:
        raise SystemExit("--from-bundle is required with --extend.")
    if args.from_bundle and not args.extend:
        raise SystemExit("--from-bundle can only be used with --extend.")
    if args.from_run and not args.extend:
        raise SystemExit("--from-run can only be used with --extend.")

    idea_arg = args.extend if args.extend else args.idea
    if not idea_arg:
        raise SystemExit("Either --idea or --extend is required.")

    return (
        resolve_path_maybe_relative(Path(idea_arg), repo_root=repo_root),
        resolve_path_maybe_relative(Path(args.from_bundle), repo_root=repo_root) if args.from_bundle else None,
        resolve_path_maybe_relative(Path(args.from_run), repo_root=repo_root) if args.from_run else None,
        resolve_path_maybe_relative(Path(args.impl_root), repo_root=repo_root),
    )


def main():
    ap = build_parser()

    args = ap.parse_args()
    repo_root = resolve_path_maybe_relative(Path(args.repo), repo_root=Path.cwd()).resolve()
    if not repo_root.is_dir():
        raise SystemExit(f"--repo is not a directory: {repo_root}")

    if args.cmd == "init":
        init_target_repo(repo_root=repo_root)
        return

    if args.cmd == "bundle":
        idea_path, extend_from_bundle, extend_from_run, impl_root = resolve_bundle_request(args, repo_root=repo_root)
        bdir = make_bundle(
            repo_root,
            idea_path=idea_path,
            bundles_root=repo_root / "bundles",
            extend_from_bundle=extend_from_bundle,
            extend_from_run=extend_from_run,
            impl_root=impl_root,
        )
        print(f"Bundle created: {bdir}")
        print(f"Run Auto (recommended): mini-fars auto --repo {repo_root} --bundle {bdir}")
        print(f"Manual fallback: mini-fars codex --repo {repo_root} --bundle {bdir}")
        return

    bdir = resolve_path_maybe_relative(Path(args.bundle), repo_root=repo_root)

    if args.cmd == "auto":
        run_dir = auto_bundle(repo_root, bdir, max_retries_per_milestone=args.retries)
        print(f"AUTO complete. Logs: {run_dir}")
        return

    if args.cmd == "codex":
        prompt_path = bdir / "prompt.md"
        if not prompt_path.exists():
            raise SystemExit(f"Missing prompt: {prompt_path}")
        _run_codex_guarded(
            prompt_path=prompt_path,
            repo_root=repo_root,
            bundle_dir=bdir,
            full_auto=not args.no_full_auto,
        )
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
