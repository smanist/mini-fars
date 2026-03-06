from __future__ import annotations
from pathlib import Path
import json
import hashlib
import subprocess
from typing import Any

from .checks import check_run
from .idea_milestones import extract_idea_milestones, extract_support_resources
from .utils import (
    RUN_META_FILENAME,
    bundle_id_from_bundle_dir,
    idea_slug_from_bundle,
    load_bundle_meta,
    load_yaml,
    now_id,
    resolve_path_maybe_relative,
    save_text,
    slug_component,
)

EXCLUDE_DIRS = {".venv", "__pycache__", "runs", "bundles", ".git"}

def repo_tree(repo_root: Path) -> list[str]:
    out = []
    for p in sorted(repo_root.rglob("*")):
        rel = p.relative_to(repo_root)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if p.is_file():
            out.append(str(rel))
    return out

def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def git_head(repo_root: Path) -> str | None:
    try:
        p = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(repo_root), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return p.stdout.decode().strip()
    except Exception:
        return None


def _path_for_meta(path: Path, repo_root: Path) -> str:
    try:
        return str(path.resolve().relative_to(repo_root.resolve()).as_posix())
    except Exception:
        return str(path.resolve())


def _latest_by_mtime(paths: list[Path]) -> Path | None:
    if not paths:
        return None
    return max(paths, key=lambda p: (p.stat().st_mtime, p.name))


def _resolve_support_paths(
    idea_path: Path,
    support_resources: list[str],
) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()
    base_dir = idea_path.parent
    for raw in support_resources:
        resource = Path(raw)
        if not resource.is_absolute():
            resource = base_dir / resource
        resolved = resource.resolve()
        key = str(resolved)
        if key in seen:
            continue
        seen.add(key)
        if not resolved.exists():
            raise FileNotFoundError(
                f"Support resource does not exist: {raw} (resolved: {resolved})"
            )
        if not (resolved.is_file() or resolved.is_dir()):
            raise ValueError(
                f"Support resource must be a file or directory: {raw} (resolved: {resolved})"
            )
        out.append(resolved)
    return out


def _resolve_impl_root_inside_repo(repo_root: Path, impl_root: Path) -> tuple[Path, str]:
    resolved = resolve_path_maybe_relative(impl_root, repo_root=repo_root).resolve()
    repo_resolved = repo_root.resolve()
    try:
        rel = resolved.relative_to(repo_resolved)
    except ValueError as e:
        raise ValueError(
            f"--impl-root must resolve inside target repo {repo_resolved}: {resolved}"
        ) from e

    rel_posix = rel.as_posix() if rel.as_posix() else "."
    return resolved, rel_posix


def _resolve_parent_run_dir(
    repo_root: Path,
    parent_bundle_dir: Path,
    parent_plan: dict[str, Any],
    from_run: Path | None,
) -> Path:
    artifacts = parent_plan.get("artifacts", {})
    runs_dir_raw = artifacts.get("runs_dir", "runs")
    runs_root = resolve_path_maybe_relative(runs_dir_raw, repo_root=repo_root)
    required = list(artifacts.get("required_files", ["metrics.json", "report.md"]))
    optional = list(artifacts.get("optional_globs", ["figures/*.png"]))

    if from_run is not None:
        run_dir = resolve_path_maybe_relative(from_run, repo_root=repo_root)
        if not run_dir.is_dir():
            raise FileNotFoundError(f"--from-run is not a directory: {run_dir}")
        problems = check_run(run_dir, required_files=required, optional_globs=optional)
        if problems:
            raise ValueError("--from-run does not satisfy parent artifact checks: " + "; ".join(problems))
        return run_dir

    if not runs_root.is_dir():
        raise FileNotFoundError(f"Parent runs directory does not exist: {runs_root}")

    parent_bundle_id = bundle_id_from_bundle_dir(parent_bundle_dir)
    parent_bundle_meta_path = _path_for_meta(parent_bundle_dir, repo_root)
    parent_bundle_abs = str(parent_bundle_dir.resolve())
    parent_idea_slug = idea_slug_from_bundle(parent_bundle_dir, repo_root=repo_root, default="idea")

    tagged_valid: list[Path] = []
    legacy_valid: list[Path] = []
    for run_dir in runs_root.iterdir():
        if not run_dir.is_dir():
            continue
        problems = check_run(run_dir, required_files=required, optional_globs=optional)
        if problems:
            continue

        run_meta_path = run_dir / RUN_META_FILENAME
        if run_meta_path.exists():
            try:
                run_meta = json.loads(run_meta_path.read_text(encoding="utf-8"))
            except Exception:
                run_meta = {}
            if isinstance(run_meta, dict):
                meta_bid = str(run_meta.get("bundle_id", "")).strip()
                meta_bdir = str(run_meta.get("bundle_dir", "")).strip()
                meta_bdir_abs = str(resolve_path_maybe_relative(meta_bdir, repo_root=repo_root).resolve()) if meta_bdir else ""
                if meta_bid == parent_bundle_id or meta_bdir == parent_bundle_meta_path or meta_bdir_abs == parent_bundle_abs:
                    tagged_valid.append(run_dir)
                    continue

        if run_dir.name.startswith(f"{parent_idea_slug}_run_"):
            legacy_valid.append(run_dir)

    selected = _latest_by_mtime(tagged_valid) or _latest_by_mtime(legacy_valid)
    if selected is None:
        raise RuntimeError(
            f"No valid completed runs found for parent bundle {parent_bundle_dir}. "
            f"Expected at least one run under {runs_root} passing parent artifact checks."
        )
    return selected

PLAN_SCHEMA_DOC = """# plan.generated.yaml schema (generic)

run:
  name: <string>
  walltime_minutes: <int>          # hard timeout enforced by mini-fars
  workdir: <string|null>           # optional, default repo root
  command: <string>                # REQUIRED: shell command executed by mini-fars run
  expected_exit_code: <int>        # optional, default 0
  env: {KEY: VALUE, ...}           # optional environment variables

artifacts:
  runs_dir: "runs"
  required_files:
    - "metrics.json"
    - "report.md"
  optional_globs:
    - "figures/*.png"

milestones:                         # optional but recommended
  - id: <string>
    goal: <string>
    verify:                         # list of shell commands to run locally
      - <string>
    retry_hint: <string>            # optional: what to tell Codex when verify fails

# Free-form sections that Codex can define:
experiment: {...}                  # problem definition, data, model, etc.
metrics: {...}                     # what to compute and how to name keys
plots: {...}                       # what plots to generate
notes: <string>                    # optional
"""

def build_prompt(
    repo_root: Path,
    idea_text: str,
    bundle_rel: str,
    idea_slug: str = "idea",
    impl_root_rel: str = ".",
    extension_context: dict[str, str] | None = None,
    support_paths: list[str] | None = None,
) -> str:
    tree = repo_tree(repo_root)
    user_milestones = extract_idea_milestones(idea_text)
    idea_slug = slug_component(idea_slug, default="idea")
    impl_root_rel = (impl_root_rel or ".").strip() or "."
    impl_glob = "**" if impl_root_rel == "." else f"{impl_root_rel}/**"
    impl_root_display = "." if impl_root_rel == "." else impl_root_rel

    # Strongly pin locations so Codex doesn't restructure the repo.
    allowed_create = [
        impl_glob,
        f"{bundle_rel}/plan.generated.yaml",
    ]
    allowed_edit = [
        impl_glob,
        f"{bundle_rel}/plan.generated.yaml",
    ]
    forbidden_edit: list[str] = []
    parent_bundle = ""
    parent_run_dir = ""
    if extension_context:
        parent_bundle = extension_context.get("parent_bundle", "")
        parent_run_dir = extension_context.get("parent_run_dir", "")

    parts = []
    parts.append("You are Codex running locally and you CAN edit the repository files directly.")
    parts.append("")
    parts.append("## Objective (must follow exactly)")
    parts.append("You must do TWO phases in order:")
    parts.append(f"PHASE A (plan mode): Create `{bundle_rel}/plan.generated.yaml` using the schema below.")
    parts.append("PHASE B (implementation): Implement the experiment code so that `mini-fars run --bundle "
                 + bundle_rel + "` succeeds.")
    parts.append("")
    parts.append("## Hard constraints")
    parts.append("- CPU only.")
    parts.append("- run.walltime_minutes MUST be 2 unless the user explicitly requests otherwise in the idea.")
    parts.append("- The experiment itself should typically finish in <= 20 seconds.")
    parts.append("- Keep dependencies minimal; prefer stdlib. If needed, you MAY use numpy/matplotlib, but:")
    parts.append("  - DO NOT edit pyproject.toml unless absolutely required.")
    parts.append("")
    parts.append("## Allowed file operations (VERY IMPORTANT)")
    parts.append("You MAY CREATE ONLY these paths:")
    for p in allowed_create:
        parts.append(f"- {p}")
    parts.append("You MAY EDIT ONLY these paths (and only if necessary):")
    for p in allowed_edit:
        parts.append(f"- {p}")
    if forbidden_edit:
        parts.append("You MUST NOT edit these files:")
        for p in forbidden_edit:
            parts.append(f"- {p}")
    parts.append("")
    parts.append("## Required integration contract")
    parts.append("Your implementation MUST provide a runnable entrypoint referenced by plan.run.command.")
    parts.append(f"Put all new/changed implementation files under: `{impl_root_display}`")
    parts.append("Use repository-native entrypoints/build tools; choose run.command accordingly.")
    parts.append(
        f"run.command MUST consume the generated plan file at `{bundle_rel}/plan.generated.yaml` (directly or indirectly)."
    )
    parts.append("")
    parts.append("## Required outputs")
    parts.append("Use this run-id prefix for grouping:")
    parts.append(f"- `{idea_slug}_run_`")
    parts.append("Your experiment MUST create a new run directory:")
    parts.append(f"- runs/{idea_slug}_run_<timestamp>/")
    parts.append("And write at least:")
    parts.append(f"- runs/{idea_slug}_run_<timestamp>/metrics.json   (JSON dict with numeric scalars)")
    parts.append(f"- runs/{idea_slug}_run_<timestamp>/report.md      (summary: plan + command + key results)")
    parts.append(f"- runs/{idea_slug}_run_<timestamp>/figures/*.png  (optional but recommended)")
    parts.append("")
    parts.append("## Plan schema (PHASE A)")
    parts.append("```yaml")
    parts.append(PLAN_SCHEMA_DOC.rstrip())
    parts.append("```")
    parts.append("")
    if support_paths:
        parts.append("## Support Resources (read-only)")
        parts.append("You MAY read these support resources:")
        for support in support_paths:
            parts.append(f"- `{support}`")
        parts.append(
            "You MUST NOT modify, delete, or rename any support resource path listed above."
        )
        parts.append("")
    if extension_context:
        parts.append("## Extension Context")
        parts.append("This idea extends a completed parent bundle.")
        if parent_bundle:
            parts.append(f"- Parent bundle: `{parent_bundle}`")
        if parent_run_dir:
            parts.append(f"- Parent run (default reference): `{parent_run_dir}`")
        parts.append("- You MAY read files from the parent run outputs.")
        parts.append("- You MUST NOT modify, delete, or rename anything under the parent run directory.")
        parts.append(f"- You MUST keep new/changed implementation files under `{impl_root_display}`.")
        parts.append("")
    parts.append("## Plan requirements (important)")
    parts.append("The generated plan MUST include a `milestones` section.")
    parts.append("Use incremental milestones so development proceeds one step at a time.")
    parts.append("")
    if user_milestones:
        parts.append("The user idea includes problem-specific milestones; these are REQUIRED.")
        parts.append("You MUST preserve them one-by-one in `plan.milestones`.")
        parts.append("Milestone ID contract (strict):")
        parts.append("- First milestone MUST be `M1_plan`.")
        parts.append("- Then add exactly one milestone per user milestone using IDs `U1`, `U2`, ... in user order.")
        parts.append("- Do NOT merge multiple user milestones into one.")
        parts.append("- Do NOT skip any user milestone.")
        parts.append("- If a user milestone has verify conditions, your `verify` commands MUST explicitly assert them.")
        parts.append("")
        parts.append("Required milestone structure for this idea:")
        parts.append("1) M1_plan")
        parts.append("   - Goal: produce a valid plan.generated.yaml and set run.command.")
        parts.append("   - Verification: YAML loads successfully.")
        for i, ms in enumerate(user_milestones, start=1):
            parts.append("")
            parts.append(f"{i + 1}) U{i}  (maps to user milestone: {ms.title})")
            if ms.goal:
                parts.append(f"   - User goal: {ms.goal}")
            if ms.depends_on:
                parts.append(f"   - User depends_on: {ms.depends_on}")
            if ms.deliverables:
                parts.append(f"   - User deliverables: {ms.deliverables}")
            if ms.verify:
                parts.append("   - User verify conditions that MUST be enforced:")
                for cond in ms.verify:
                    parts.append(f"     - {cond}")
            else:
                parts.append("   - Add at least one concrete verify command for this milestone.")
        parts.append("")
    else:
        parts.append("Recommended milestone structure:")
        parts.append("1) M1_plan")
        parts.append("   - Goal: produce a valid plan.generated.yaml and set run.command.")
        parts.append("   - Verification: YAML loads successfully.")
        parts.append("")
        parts.append("2) M2_minimal_run")
        parts.append("   - Goal: implement a minimal runnable experiment.")
        parts.append("   - Verification: `mini-fars run` and `mini-fars check` succeed.")
        parts.append("")
        parts.append("3) M3_quality")
        parts.append("   - Goal: improve experiment quality and diagnostics.")
        parts.append("   - Verification: same checks plus metrics/plots improvements.")
        parts.append("")
    parts.append("Each milestone must include:")
    parts.append("- id")
    parts.append("- goal")
    parts.append("- verify (list of shell commands)")
    parts.append("- retry_hint (optional guidance for fixing failures)")
    parts.append("")
    parts.append("Do NOT attempt to complete all milestones at once.")
    parts.append("Focus only on the current milestone and make verification pass.")
    parts.append("## User idea")
    parts.append(idea_text.strip())
    parts.append("")
    parts.append("## Repo tree (paths)")
    parts.append("\n".join(tree))
    parts.append("")
    parts.append("## Implementation guidelines (PHASE B)")
    parts.append("- The plan schema is generic: you may create any experiment described in the idea.")
    parts.append("- Ensure determinism: fixed seed if applicable.")
    parts.append("- Use robust file I/O: mkdir(parents=True, exist_ok=True).")
    parts.append("- Prefer a small, clean implementation (few files).")
    parts.append("")
    parts.append("## Final verification (MANDATORY)")
    parts.append("After implementing, run these commands and fix issues until they succeed:")
    parts.append(f"1) mini-fars run --bundle {bundle_rel}")
    parts.append(f"2) mini-fars check --bundle {bundle_rel}")
    parts.append("")
    parts.append("Proceed to edit the repository directly. Do NOT output a patch.")
    return "\n".join(parts)

def make_bundle(
    repo_root: Path,
    idea_path: Path,
    bundles_root: Path,
    *,
    extend_from_bundle: Path | None = None,
    extend_from_run: Path | None = None,
    impl_root: Path | None = None,
) -> Path:
    bundles_root.mkdir(parents=True, exist_ok=True)
    bid = now_id()
    bdir = bundles_root / bid
    bdir.mkdir(parents=True, exist_ok=False)

    idea_path = resolve_path_maybe_relative(idea_path, repo_root=repo_root)
    idea_text = idea_path.read_text(encoding="utf-8")
    idea_slug = slug_component(idea_path.stem, default="idea")
    impl_root_raw = impl_root if impl_root is not None else Path(".")
    impl_root_abs, impl_root_rel = _resolve_impl_root_inside_repo(repo_root=repo_root, impl_root=impl_root_raw)
    support_resources = extract_support_resources(idea_text)
    support_paths_abs = _resolve_support_paths(idea_path, support_resources)
    support_paths_meta = [_path_for_meta(p, repo_root) for p in support_paths_abs]
    extension_context: dict[str, str] | None = None
    parent_bundle_dir: Path | None = None
    parent_bundle_meta: dict[str, Any] | None = None
    parent_run_dir: Path | None = None

    if extend_from_bundle is not None:
        parent_bundle_dir = resolve_path_maybe_relative(extend_from_bundle, repo_root=repo_root)
        if not parent_bundle_dir.is_dir():
            raise FileNotFoundError(f"--from-bundle does not exist: {parent_bundle_dir}")
        parent_meta_path = parent_bundle_dir / "meta.json"
        parent_plan_path = parent_bundle_dir / "plan.generated.yaml"
        if not parent_meta_path.exists():
            raise FileNotFoundError(f"Parent bundle meta.json is missing: {parent_meta_path}")
        if not parent_plan_path.exists():
            raise FileNotFoundError(f"Parent bundle plan.generated.yaml is missing: {parent_plan_path}")

        parent_bundle_meta = load_bundle_meta(parent_bundle_dir)
        parent_plan = load_yaml(parent_plan_path)
        parent_run_dir = _resolve_parent_run_dir(
            repo_root=repo_root,
            parent_bundle_dir=parent_bundle_dir,
            parent_plan=parent_plan,
            from_run=extend_from_run,
        )
        extension_context = {
            "parent_bundle": _path_for_meta(parent_bundle_dir, repo_root),
            "parent_run_dir": _path_for_meta(parent_run_dir, repo_root),
            "parent_idea_slug": idea_slug_from_bundle(parent_bundle_dir, repo_root=repo_root, default="idea"),
        }

    prompt = build_prompt(
        repo_root,
        idea_text=idea_text,
        bundle_rel=str((Path("bundles") / bid).as_posix()),
        idea_slug=idea_slug,
        impl_root_rel=impl_root_rel,
        extension_context=extension_context,
        support_paths=support_paths_meta,
    )

    save_text(prompt + "\n", bdir / "prompt.md")

    meta = {
        "bundle_id": bid,
        "idea_path": _path_for_meta(idea_path, repo_root),
        "idea_slug": idea_slug,
        "bundle_dir": str((Path("bundles")/bid).as_posix()),
        "impl_root": _path_for_meta(impl_root_abs, repo_root),
        "repo_head": git_head(repo_root),
        "idea_sha256": sha256_text(idea_text),
        "support_paths": support_paths_meta,
    }
    if parent_bundle_dir is not None and parent_bundle_meta is not None and parent_run_dir is not None:
        meta.update(
            {
                "is_extension": True,
                "parent_bundle": _path_for_meta(parent_bundle_dir, repo_root),
                "parent_bundle_id": bundle_id_from_bundle_dir(parent_bundle_dir),
                "parent_idea_slug": idea_slug_from_bundle(parent_bundle_dir, repo_root=repo_root, default="idea"),
                "parent_run_dir": _path_for_meta(parent_run_dir, repo_root),
            }
        )
    save_text(json.dumps(meta, indent=2) + "\n", bdir / "meta.json")
    return bdir
