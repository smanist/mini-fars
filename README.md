# mini-fars (generic, Codex plan-mode)

User provides only an **idea.md**. `mini-fars bundle` generates a **prompt bundle**.
Paste the prompt into the **local Codex app** (plan mode + agent mode).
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

# Paste bundles/<id>/prompt.md into local Codex app.
# IMPORTANT: run Codex in *plan mode first*, then let it implement.

mini-fars run   --bundle bundles/<id>
mini-fars check --bundle bundles/<id>
```

Outputs should be written by your experiment code under:
- runs/<run_id>/metrics.json
- runs/<run_id>/report.md
- runs/<run_id>/figures/*.png (optional but recommended)

## How `mini-fars run` works

It reads `bundles/<id>/plan.generated.yaml` and executes `run.command` (a shell command)
with a hard timeout equal to `run.walltime_minutes`.
