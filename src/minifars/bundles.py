from __future__ import annotations
from pathlib import Path
import json
import hashlib
import subprocess

from .idea_milestones import extract_idea_milestones
from .utils import now_id, save_text, slug_component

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

def build_prompt(repo_root: Path, idea_text: str, bundle_rel: str, idea_slug: str = "idea") -> str:
    tree = repo_tree(repo_root)
    user_milestones = extract_idea_milestones(idea_text)
    idea_slug = slug_component(idea_slug, default="idea")

    # Strongly pin locations so Codex doesn't restructure the repo.
    allowed_create = [
        "src/minifars_exp/**",
        f"{bundle_rel}/plan.generated.yaml",
    ]
    allowed_edit = [
        "src/minifars/**",  # only if necessary for integration
        f"{bundle_rel}/plan.generated.yaml",
    ]
    forbidden_edit = [
        "pyproject.toml",
        "src/minifars/bundles.py",
        "src/minifars/runner.py",
        "src/minifars/cli.py",
    ]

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
    parts.append("You MUST NOT edit these files:")
    for p in forbidden_edit:
        parts.append(f"- {p}")
    parts.append("")
    parts.append("## Required integration contract")
    parts.append("Your implementation MUST provide a runnable entrypoint referenced by plan.run.command.")
    parts.append("Recommendation: create `src/minifars_exp/run_experiment.py` and set:")
    parts.append(f"- run.command: `python -m minifars_exp.run_experiment --config {bundle_rel}/plan.generated.yaml`")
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

def make_bundle(repo_root: Path, idea_path: Path, bundles_root: Path) -> Path:
    bundles_root.mkdir(parents=True, exist_ok=True)
    bid = now_id()
    bdir = bundles_root / bid
    bdir.mkdir(parents=True, exist_ok=False)

    idea_text = idea_path.read_text(encoding="utf-8")
    idea_slug = slug_component(idea_path.stem, default="idea")
    prompt = build_prompt(
        repo_root,
        idea_text=idea_text,
        bundle_rel=str((Path("bundles") / bid).as_posix()),
        idea_slug=idea_slug,
    )

    save_text(prompt + "\n", bdir / "prompt.md")

    meta = {
        "bundle_id": bid,
        "idea_path": str(idea_path),
        "idea_slug": idea_slug,
        "bundle_dir": str((Path("bundles")/bid).as_posix()),
        "repo_head": git_head(repo_root),
        "idea_sha256": sha256_text(idea_text),
    }
    save_text(json.dumps(meta, indent=2) + "\n", bdir / "meta.json")
    return bdir
