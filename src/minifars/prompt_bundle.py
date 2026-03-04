from __future__ import annotations
from pathlib import Path
from .bundles import list_repo_files, read_text

EMBED_FILES = [
  "pyproject.toml",
  "configs/plan.template.yaml",
  "src/minifars/cli.py",
  "src/minifars/prompt_bundle.py",
  "src/minifars/local_planner.py",
  "src/minifars/bundles.py",
  "src/minifars/utils.py",
]

def build_prompt(repo_root: Path, idea_text: str, plan_text: str, bundle_id: str) -> str:
    tree = list_repo_files(repo_root)

    parts = []
    parts.append("You are Codex running inside ChatGPT. You will generate a patch for a local repo.")
    parts.append("")
    parts.append("## Task")
    parts.append("Create from scratch a small Python package `minifars_exp` that implements the user's idea below.")
    parts.append("It must be CPU-only and fast, and must include a runnable entrypoint.")
    parts.append("")
    parts.append("## Hard constraints")
    parts.append("- CPU only")
    parts.append("- Must finish in <= 10 seconds for the default plan (the walltime limit is 2 minutes).")
    parts.append(f"- Must run: `python -m minifars_exp.run --config bundles/{bundle_id}/plan.generated.yaml`")
    parts.append("- Must write outputs under `runs/<run_id>/`:")
    parts.append("  - metrics.json (including max error and L2 error)")
    parts.append("  - report.md (brief summary + metrics + file paths)")
    parts.append("  - figures/u_plot.png (numerical vs analytic)")
    parts.append("")
    parts.append("## Definition of done (must satisfy all)")
    parts.append("1) The entrypoint runs end-to-end without errors on CPU.")
    parts.append("2) Implements 1D Laplace u''(x)=0 on [0,1] with Dirichlet BC u(0)=0, u(1)=1 using finite differences and SOR.")
    parts.append("3) Uses analytic solution u(x)=x to compute errors: max error and L2 error.")
    parts.append("4) Saves a plot comparing numerical vs analytic.")
    parts.append("5) No new dependencies beyond pyproject.toml.")
    parts.append("")
    parts.append("## User idea (requirements)")
    parts.append(idea_text.strip())
    parts.append("")
    parts.append("## Generated plan (YAML) to support")
    parts.append("```yaml")
    parts.append(plan_text.strip())
    parts.append("```")
    parts.append("")
    parts.append("## Repo tree (paths)")
    parts.append("\n".join(tree))
    parts.append("")
    parts.append("## Editable scope")
    parts.append("- You MAY create/edit files under: src/minifars_exp/** and tests/**")
    parts.append("- You MAY add a console entrypoint to pyproject.toml ONLY if needed (prefer module entrypoint).")
    parts.append("- You MUST NOT edit anything under src/minifars/** (the bundle/apply/run CLI).")
    parts.append("")
    parts.append("## Embedded repo files (current contents)")
    for rel in EMBED_FILES:
        txt = read_text(repo_root, rel)
        parts.append(f"### FILE: {rel}")
        parts.append("```")
        parts.append(txt.rstrip())
        parts.append("```")
        parts.append("")
    parts.append("## Output format")
    parts.append("Return ONLY a unified diff patch compatible with `git apply`.")
    parts.append("No markdown fences, no commentary.")
    return "\n".join(parts)
