# mini-fars (generic, Codex-backed auto mode)

`mini-fars` is a standalone automation tool. It operates on a **target repository**
provided by `--repo`.

User provides an **idea.md**. `mini-fars bundle` generates a **prompt bundle**.
`mini-fars auto` then runs Codex + milestone verification automatically in the target repo.
Codex will:
1) create `bundles/<id>/plan.generated.yaml` (generic schema)
2) implement code in the target repo (constrained by `--impl-root`)
3) ensure `mini-fars run --bundle bundles/<id>` works under the specified walltime

No API key needed (Stage-2).

## Quickstart

```bash
# Install mini-fars as an isolated tool (recommended).
pipx install --editable /path/to/mini-fars

# In each target repo, use its own .venv for project dependencies.
cd /path/to/target-repo
mini-fars init --repo /path/to/target-repo
# The command is idempotent and will:
# - git init (if missing)
# - create .venv (if missing)
# - install matplotlib (if missing)
# - warm matplotlib cache
# - ensure .gitignore has .venv/, runs/, bundles/
# It also prints an activation hint.
source .venv/bin/activate

# You can run mini-fars from anywhere by passing --repo.
mini-fars bundle --repo /path/to/target-repo --idea ideas/example_idea.md

# Extension workflow (idea B extends completed idea A):
# mini-fars bundle --repo /path/to/target-repo --extend ideas/idea_b.md --from-bundle bundles/<idea_a_bundle_id>
# Optional explicit parent run override:
# mini-fars bundle --repo /path/to/target-repo --extend ideas/idea_b.md --from-bundle bundles/<idea_a_bundle_id> --from-run runs/<idea_a_run_dir>

# Recommended default path:
mini-fars auto --repo /path/to/target-repo --bundle bundles/<id>

# Manual fallback:
# mini-fars codex --repo /path/to/target-repo --bundle bundles/<id>
# mini-fars run   --repo /path/to/target-repo --bundle bundles/<id>
# mini-fars check --repo /path/to/target-repo --bundle bundles/<id>
```

## Python environments (recommended)

- `mini-fars` itself should be installed once via `pipx` (tool environment).
- Each target repo should have its own local `.venv` for project/runtime dependencies.
- `--repo` controls filesystem context only; it does not pick Python interpreters automatically.
- For reliable execution, ensure generated `run.command` uses the target repo interpreter explicitly, for example:
  - `./.venv/bin/python ...`
- A practical way to enforce this is to state it in the idea file `## Notes` section.

Artifacts are stored in the target repo root:
- bundles/<id>/...
- runs/<idea>_run_<timestamp>/metrics.json
- runs/<idea>_run_<timestamp>/report.md
- runs/<idea>_run_<timestamp>/figures/*.png (optional but recommended)

`mini-fars auto` logs are written under `runs/<idea>_auto_<timestamp>/`.
`mini-fars run` execution logs are written as `runs/<idea>_runner_<timestamp>.log`.

## Implementation root (`--impl-root`)

`mini-fars bundle` accepts `--impl-root` to constrain generated implementation edits.

- Default: repo root (`.`), which allows edits anywhere in the target repo.
- If set, Codex should only create/edit implementation files under that subtree.
- `--impl-root` must resolve inside `--repo`, otherwise bundle creation fails.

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
