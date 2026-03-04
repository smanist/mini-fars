from __future__ import annotations
from pathlib import Path
import json
import hashlib
import subprocess

from .utils import now_id, save_text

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
  env: {KEY: VALUE, ...}           # optional environment variables

artifacts:
  runs_dir: "runs"                 # where the experiment should write outputs
  required_files:
    - "metrics.json"
    - "report.md"
  optional_globs:
    - "figures/*.png"

# Free-form sections that Codex can define:
experiment: {...}                  # problem definition, data, model, etc.
metrics: {...}                     # what to compute and how to name keys
plots: {...}                       # what plots to generate
notes: <string>                    # optional
"""

def build_prompt(repo_root: Path, idea_text: str, bundle_rel: str) -> str:
    tree = repo_tree(repo_root)

    parts = []
    parts.append("You are Codex running locally and you CAN edit the repository files directly.")
    parts.append("")
    parts.append("## Objective")
    parts.append("Given the user's idea, do TWO steps:")
    parts.append("A) In *plan mode*, create a generic plan file at:")
    parts.append(f"   {bundle_rel}/plan.generated.yaml")
    parts.append("   using the schema below (you may add extra fields, but must include run.command and run.walltime_minutes).")
    parts.append("B) Implement the experiment code so that running `mini-fars run --bundle " + bundle_rel + "` succeeds.")
    parts.append("")
    parts.append("## Hard constraints")
    parts.append("- Must run on CPU.")
    parts.append("- run.walltime_minutes MUST be 2 (unless user explicitly requests otherwise).")
    parts.append("- The experiment itself should typically finish in <= 20 seconds.")
    parts.append("- Keep dependencies minimal. Prefer stdlib. If needed, add numpy/matplotlib only (but do NOT edit pyproject.toml unless absolutely necessary).")
    parts.append("")
    parts.append("## Required outputs")
    parts.append("Your experiment MUST write outputs to: runs/<run_id>/")
    parts.append("- metrics.json  (JSON dict with numeric scalars)")
    parts.append("- report.md     (human-readable summary, include the command used and key metrics)")
    parts.append("- figures/*.png (optional but recommended)")
    parts.append("")
    parts.append("## plan schema")
    parts.append("```yaml")
    parts.append(PLAN_SCHEMA_DOC.rstrip())
    parts.append("```")
    parts.append("")
    parts.append("## User idea")
    parts.append(idea_text.strip())
    parts.append("")
    parts.append("## Repo tree (paths)")
    parts.append("\n".join(tree))
    parts.append("")
    parts.append("## Implementation guidance (strongly recommended)")
    parts.append("- Create a new package under `src/exp/` or `src/minifars_exp/` with a runnable module, e.g. `python -m exp.main --config <plan_path>`.")
    parts.append("- In plan.generated.yaml set run.command accordingly, using the bundle's plan path.")
    parts.append("- Use deterministic seeds; write a run_id timestamp; ensure directories exist.")
    parts.append("- Add a tiny self-test or smoke test if helpful.")
    parts.append("")
    parts.append("## Finish")
    parts.append("After writing the plan and code, run the command locally and fix any errors.")
    parts.append("Proceed to edit the repository directly. Do NOT output a patch.")
    return "\n".join(parts)

def make_bundle(repo_root: Path, idea_path: Path, bundles_root: Path) -> Path:
    bundles_root.mkdir(parents=True, exist_ok=True)
    bid = now_id()
    bdir = bundles_root / bid
    bdir.mkdir(parents=True, exist_ok=False)

    idea_text = idea_path.read_text(encoding="utf-8")
    prompt = build_prompt(repo_root, idea_text=idea_text, bundle_rel=str((Path("bundles")/bid).as_posix()))

    save_text(prompt + "\n", bdir / "prompt.md")

    meta = {
        "bundle_id": bid,
        "idea_path": str(idea_path),
        "bundle_dir": str((Path("bundles")/bid).as_posix()),
        "repo_head": git_head(repo_root),
        "idea_sha256": sha256_text(idea_text),
    }
    save_text(json.dumps(meta, indent=2) + "\n", bdir / "meta.json")
    return bdir
