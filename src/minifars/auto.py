from __future__ import annotations
import os
import subprocess
from pathlib import Path
from typing import Any

from .utils import load_yaml, now_id

def _require_codex_cli() -> None:
    from shutil import which
    if which("codex") is None:
        raise SystemExit("codex CLI not found on PATH.")

def _run_cmd(cmd: str, cwd: Path, timeout_sec: int) -> tuple[int, str]:
    p = subprocess.run(
        cmd, cwd=str(cwd), shell=True, timeout=timeout_sec,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        env=os.environ,
    )
    out = p.stdout.decode("utf-8", errors="replace")
    return p.returncode, out

def _run_codex_exec(prompt_text: str, repo_root: Path, events_jsonl: Path, progress_log: Path, full_auto: bool = True) -> None:
    _require_codex_cli()
    cmd = ["codex", "exec"]
    if full_auto:
        cmd.append("--full-auto")
    cmd.append("--json")  # JSONL stream on stdout

    with open(events_jsonl, "ab") as jout, open(progress_log, "ab") as jerr:
        p = subprocess.run(
            cmd,
            input=prompt_text.encode("utf-8"),
            cwd=str(repo_root),
            stdout=jout,
            stderr=jerr,
        )
    if p.returncode != 0:
        raise RuntimeError(f"codex exec failed (see {progress_log} and {events_jsonl})")

def _read_prompt(bundle_dir: Path) -> str:
    return (bundle_dir / "prompt.md").read_text(encoding="utf-8")

def _append_feedback(prompt: str, feedback: str) -> str:
    return (
        prompt
        + "\n\n## Verification feedback\n"
        + feedback.strip()
        + "\n\nFix ONLY what is required to pass the verification commands for the current milestone.\n"
    )

def auto_bundle(repo_root: Path, bundle_dir: Path, max_retries_per_milestone: int = 2) -> Path:
    """
    Returns run_dir where logs are written.
    """
    plan_path = bundle_dir / "plan.generated.yaml"
    # run_id for logs
    run_id = now_id()
    run_dir = (repo_root / "runs" / f"auto_{run_id}")
    run_dir.mkdir(parents=True, exist_ok=True)

    events_jsonl = run_dir / "codex.events.jsonl"
    progress_log = run_dir / "codex.progress.log"

    base_prompt = _read_prompt(bundle_dir)

    # Phase A: ensure plan exists (Codex is supposed to create it)
    prompt = base_prompt
    _run_codex_exec(prompt, repo_root, events_jsonl, progress_log, full_auto=True)

    if not plan_path.exists():
        # Force Codex to create it
        prompt = _append_feedback(base_prompt, f"plan.generated.yaml is missing at {plan_path}. Create it.")
        _run_codex_exec(prompt, repo_root, events_jsonl, progress_log, full_auto=True)

    plan = load_yaml(plan_path)
    milestones = plan.get("milestones", None)
    if not milestones:
        # Fallback milestones if Codex didn't add them
        milestones = [
            {"id": "M_minimal", "goal": "Make run succeed", "verify": [f"mini-fars run --bundle {bundle_dir}", f"mini-fars check --bundle {bundle_dir}"]},
        ]

    # Execute milestone loop
    for ms in milestones:
        ms_id = ms.get("id", "M")
        verify_cmds = list(ms.get("verify", []))
        if not verify_cmds:
            continue

        for attempt in range(max_retries_per_milestone + 1):
            # verify
            failures: list[str] = []
            for vcmd in verify_cmds:
                rc, out = _run_cmd(vcmd, cwd=repo_root, timeout_sec=120)  # keep small, per verify
                (run_dir / f"verify_{ms_id}_{attempt}.log").write_text(out, encoding="utf-8")
                if rc != 0:
                    failures.append(f"$ {vcmd}\n(exit {rc})\n{out}")

            if not failures:
                break  # milestone passed

            if attempt >= max_retries_per_milestone:
                raise RuntimeError(f"Milestone {ms_id} failed after retries. See {run_dir}.")

            hint = ms.get("retry_hint", "")
            feedback = f"Milestone {ms_id} failed.\n" + ("\n\n".join(failures))
            if hint:
                feedback += "\n\nRetry hint:\n" + hint

            prompt = _append_feedback(base_prompt, feedback)
            _run_codex_exec(prompt, repo_root, events_jsonl, progress_log, full_auto=True)

    return run_dir