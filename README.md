# mini-fars (generic, Codex-backed auto mode)

User provides only an **idea.md**. `mini-fars bundle` generates a **prompt bundle**.
`mini-fars auto` then runs Codex + milestone verification automatically.
Codex will:
1) create `bundles/<id>/plan.generated.yaml` (generic schema)
2) implement the experiment code in the repo
3) ensure `mini-fars run --bundle bundles/<id>` works under the specified walltime

No API key needed (Stage-2).

## Quickstart

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .

git init
git add .
git commit -m "mini-fars scaffold"

mini-fars bundle --idea ideas/example_idea.md

# Extension workflow (idea B extends completed idea A):
# mini-fars bundle --extend ideas/idea_b.md --from-bundle bundles/<idea_a_bundle_id>
# Optional explicit parent run override:
# mini-fars bundle --extend ideas/idea_b.md --from-bundle bundles/<idea_a_bundle_id> --from-run runs/<idea_a_run_dir>

# Recommended default path:
mini-fars auto --bundle bundles/<id>

# Manual fallback:
# mini-fars codex --bundle bundles/<id>
# mini-fars run   --bundle bundles/<id>
# mini-fars check --bundle bundles/<id>
```

Outputs should be written by your experiment code under:
- runs/<idea>_run_<timestamp>/metrics.json
- runs/<idea>_run_<timestamp>/report.md
- runs/<idea>_run_<timestamp>/figures/*.png (optional but recommended)

Experiment code should be namespaced by idea under `src/minifars_exp/<idea>/`
(for example `python -m minifars_exp.<idea>.run_experiment ...`).

`mini-fars auto` logs are written under `runs/<idea>_auto_<timestamp>/`.
`mini-fars run` execution logs are written as `runs/<idea>_runner_<timestamp>.log`.

## How `mini-fars run` works

It reads `bundles/<id>/plan.generated.yaml` and executes `run.command` (a shell command)
with a hard timeout equal to `run.walltime_minutes`.

For extension bundles, the parent run directory is enforced read-only during `mini-fars run`
and `mini-fars auto`.

## Optional support resources in idea.md

You can provide additional read-only context files/directories in the idea file:

```markdown
## Support Resources
- data/problem_instance.json
- ../math/derivation.md
```

- Paths are parsed as bullet entries under `## Support Resources`.
- Relative paths are resolved against the idea file directory.
- `mini-fars bundle` fails fast if a listed support path does not exist.
- Listed support resources are treated as read-only during `mini-fars codex`,
  `mini-fars auto`, and `mini-fars run`.
- For math formulation, Markdown and small LaTeX files are preferred; PDF files are not recommended.

For a full format schema and copy/paste template, see `ideas/IDEA_SCHEMA.md`.