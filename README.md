# mini-fars (Stage 2: Plus-assisted, no stubs)

Goal: you provide ONLY an idea markdown file. `mini-fars bundle` produces a prompt you paste into ChatGPT (Codex).
Codex returns a unified diff patch that **creates the experiment code from scratch**. Then you apply and run locally.

This repo intentionally includes only:
- the `mini-fars` CLI (bundle/apply/run)
- a plan template
- your idea file(s)

Codex will create a new package (default: `minifars_exp`) containing:
- the Laplace 1D SOR solver
- evaluation vs analytic solution
- plot output
- `python -m minifars_exp.run --config <plan>` entrypoint

## Quickstart

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .

git init
git add .
git commit -m "mini-fars skeleton (no stubs)"

mini-fars bundle --idea ideas/laplace_sor.md
# open bundles/<id>/prompt.md, paste into ChatGPT Codex
# save Codex diff into bundles/<id>/patch.diff

mini-fars apply --bundle bundles/<id>
mini-fars run   --bundle bundles/<id>
```

Outputs go to `runs/<run_id>/`.
