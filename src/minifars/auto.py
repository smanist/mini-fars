from __future__ import annotations
import datetime as dt
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from .idea_milestones import IdeaMilestone, extract_idea_milestones
from .utils import (
    diff_file_snapshots,
    idea_slug_from_bundle,
    load_bundle_meta,
    load_yaml,
    now_id,
    readonly_targets_from_bundle_meta,
    snapshot_readonly_targets,
    validate_readonly_targets,
)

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

def _append_progress_lines(progress_log: Path, lines: list[str]) -> None:
    if not lines:
        return
    with progress_log.open("a", encoding="utf-8") as f:
        for line in lines:
            f.write(line.rstrip() + "\n")


def _progress_line_from_event(event: dict[str, Any]) -> str | None:
    etype = str(event.get("type", "")).strip()
    if not etype:
        return None

    if etype == "thread.started":
        tid = str(event.get("thread_id", "")).strip()
        return f"thread.started thread_id={tid}" if tid else "thread.started"

    if etype == "turn.started":
        return "turn.started"

    if etype == "turn.completed":
        usage = event.get("usage", {})
        if isinstance(usage, dict):
            it = usage.get("input_tokens")
            ot = usage.get("output_tokens")
            if it is not None or ot is not None:
                return f"turn.completed input_tokens={it} output_tokens={ot}"
        return "turn.completed"

    if etype in {"item.started", "item.completed"}:
        item = event.get("item", {})
        if not isinstance(item, dict):
            return etype
        item_id = str(item.get("id", "")).strip() or "?"
        item_type = str(item.get("type", "")).strip() or "unknown"

        if item_type == "command_execution":
            cmd = " ".join(str(item.get("command", "")).split())
            if etype == "item.started":
                return f"cmd.start id={item_id} cmd={cmd}"
            rc = item.get("exit_code")
            return f"cmd.done id={item_id} exit={rc} cmd={cmd}"

        if item_type == "agent_message" and etype == "item.completed":
            text = " ".join(str(item.get("text", "")).split())
            if len(text) > 220:
                text = text[:217] + "..."
            return f"agent.msg id={item_id} text={text}"

        return f"{etype} item_type={item_type} id={item_id}"

    return etype


def _collect_progress_from_events(events_jsonl: Path, start_offset: int) -> list[str]:
    if not events_jsonl.exists():
        return []

    with events_jsonl.open("rb") as f:
        f.seek(start_offset)
        raw = f.read().decode("utf-8", errors="replace")

    out: list[str] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except Exception:
            continue
        if not isinstance(event, dict):
            continue
        pline = _progress_line_from_event(event)
        if pline:
            out.append(pline)
    return out


def _run_codex_exec(
    prompt_text: str,
    repo_root: Path,
    events_jsonl: Path,
    progress_log: Path,
    full_auto: bool = True,
    label: str | None = None,
) -> None:
    _require_codex_cli()
    cmd = ["codex", "exec"]
    if full_auto:
        cmd.append("--full-auto")
    cmd.append("--json")  # JSONL stream on stdout

    start_offset = events_jsonl.stat().st_size if events_jsonl.exists() else 0
    started_at = dt.datetime.now().isoformat(timespec="seconds")
    start_line = f"[{started_at}] codex.exec.start"
    if label:
        start_line += f" label={label}"
    _append_progress_lines(progress_log, [start_line])

    with open(events_jsonl, "ab") as jout:
        p = subprocess.run(
            cmd,
            input=prompt_text.encode("utf-8"),
            cwd=str(repo_root),
            stdout=jout,
            stderr=subprocess.PIPE,
        )
    stderr_text = p.stderr.decode("utf-8", errors="replace") if p.stderr else ""
    event_lines = _collect_progress_from_events(events_jsonl, start_offset=start_offset)
    if event_lines:
        _append_progress_lines(progress_log, event_lines)
    if stderr_text.strip():
        stderr_snippet = " ".join(stderr_text.split())
        if len(stderr_snippet) > 300:
            stderr_snippet = stderr_snippet[:297] + "..."
        _append_progress_lines(progress_log, [f"codex.stderr {stderr_snippet}"])
    ended_at = dt.datetime.now().isoformat(timespec="seconds")
    _append_progress_lines(progress_log, [f"[{ended_at}] codex.exec.end rc={p.returncode}"])

    if p.returncode != 0:
        raise RuntimeError(f"codex exec failed (see {progress_log} and {events_jsonl})")


def _assert_readonly_targets_unchanged(readonly_targets: list[Path], before: dict[str, str], context: str) -> None:
    if not readonly_targets:
        return
    after = snapshot_readonly_targets(readonly_targets)
    changes = diff_file_snapshots(before, after)
    if not changes:
        return
    preview = "; ".join(changes[:8])
    raise RuntimeError(
        f"Read-only resources were modified during {context}. "
        + f"Targets: {', '.join(str(p) for p in readonly_targets)}. Changes: {preview}"
    )


def _run_codex_exec_guarded(
    prompt_text: str,
    repo_root: Path,
    events_jsonl: Path,
    progress_log: Path,
    *,
    full_auto: bool,
    label: str | None,
    readonly_targets: list[Path],
) -> None:
    before = snapshot_readonly_targets(readonly_targets) if readonly_targets else {}
    _run_codex_exec(
        prompt_text,
        repo_root,
        events_jsonl,
        progress_log,
        full_auto=full_auto,
        label=label,
    )
    _assert_readonly_targets_unchanged(
        readonly_targets,
        before,
        context=f"codex exec ({label or 'unlabeled'})",
    )


def _run_cmd_guarded(
    cmd: str,
    cwd: Path,
    timeout_sec: int,
    parent_run_dir: Path | None = None,
    readonly_targets: list[Path] | None = None,
) -> tuple[int, str]:
    targets = list(readonly_targets or [])
    if not targets and parent_run_dir is not None:
        targets = [parent_run_dir]
    before = snapshot_readonly_targets(targets) if targets else {}
    rc, out = _run_cmd(cmd, cwd=cwd, timeout_sec=timeout_sec)
    _assert_readonly_targets_unchanged(targets, before, context=f"verify command `{cmd}`")
    return rc, out

def _read_prompt(bundle_dir: Path) -> str:
    return (bundle_dir / "prompt.md").read_text(encoding="utf-8")

def _append_feedback(prompt: str, feedback: str) -> str:
    return (
        prompt
        + "\n\n## Verification feedback\n"
        + feedback.strip()
        + "\n\nFix ONLY what is required to pass the verification commands for the current milestone.\n"
    )


def _phase_a_prompt(base_prompt: str, bundle_dir: Path) -> str:
    return (
        base_prompt
        + "\n\n## AUTO MODE OVERRIDE (strict)\n"
        + "Execute ONLY PHASE A now.\n"
        + f"Create or update ONLY `{bundle_dir / 'plan.generated.yaml'}`.\n"
        + "Do NOT implement experiment files yet.\n"
        + "Do NOT run final verification yet.\n"
    )


def _milestone_prompt(base_prompt: str, ms: dict[str, Any], idx: int, total: int) -> str:
    ms_id = str(ms.get("id", "M")).strip() or "M"
    goal = str(ms.get("goal", "")).strip()
    verify_cmds = list(ms.get("verify", []))
    retry_hint = str(ms.get("retry_hint", "")).strip()

    lines = [
        "",
        "## AUTO MODE OVERRIDE (strict)",
        f"Current milestone: {idx}/{total} -> `{ms_id}`",
        f"Goal: {goal or '(missing goal)'}",
        "Verification commands for this milestone:",
    ]
    for cmd in verify_cmds:
        lines.append(f"- {cmd}")
    if retry_hint:
        lines.extend(["Retry hint:", retry_hint])
    lines.extend(
        [
            "You MUST work ONLY on this milestone now.",
            "Do NOT start work for later milestones.",
            "Make the smallest edit set required for this milestone verification to pass.",
        ]
    )
    return base_prompt + "\n" + "\n".join(lines) + "\n"


def _load_idea_milestones(bundle_dir: Path, repo_root: Path) -> list[IdeaMilestone]:
    meta = load_bundle_meta(bundle_dir)
    if not meta:
        return []

    idea_path_raw = str(meta.get("idea_path", "")).strip()
    if not idea_path_raw:
        return []

    idea_path = Path(idea_path_raw)
    if not idea_path.is_absolute():
        idea_path = repo_root / idea_path
    if not idea_path.exists():
        return []

    return extract_idea_milestones(idea_path.read_text(encoding="utf-8"))


_KEYWORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_STOPWORDS = {
    "true",
    "false",
    "and",
    "or",
    "not",
    "assert",
    "if",
    "then",
    "is",
    "be",
    "must",
}


def _condition_keywords(condition: str) -> list[str]:
    kws = []
    for t in _KEYWORD_RE.findall(condition):
        t_lc = t.lower()
        if t_lc in _STOPWORDS:
            continue
        kws.append(t_lc)
    return kws


def _validate_user_milestones(plan: dict[str, Any], idea_milestones: list[IdeaMilestone]) -> None:
    if not idea_milestones:
        return

    milestones = plan.get("milestones")
    if not isinstance(milestones, list) or not milestones:
        raise ValueError("plan.milestones is missing or empty.")

    id_to_ms: dict[str, dict[str, Any]] = {}
    ids_in_order: list[str] = []
    for raw in milestones:
        if not isinstance(raw, dict):
            continue
        ms_id = str(raw.get("id", "")).strip()
        if not ms_id:
            continue
        id_to_ms[ms_id] = raw
        ids_in_order.append(ms_id)

    if "M1_plan" not in id_to_ms:
        raise ValueError("Expected milestone id `M1_plan` when user milestones are present.")

    expected_ids = [f"U{i}" for i in range(1, len(idea_milestones) + 1)]
    missing = [ms_id for ms_id in expected_ids if ms_id not in id_to_ms]
    if missing:
        raise ValueError(
            "Missing user-mapped milestone ids in plan.milestones: "
            + ", ".join(missing)
            + ". Required ids are U1..Un."
        )

    positions = {ms_id: i for i, ms_id in enumerate(ids_in_order)}
    prev = positions["M1_plan"]
    for ms_id in expected_ids:
        cur = positions[ms_id]
        if cur <= prev:
            raise ValueError(
                f"Milestone `{ms_id}` must appear after previous required milestone in plan.milestones."
            )
        prev = cur

    for i, user_ms in enumerate(idea_milestones, start=1):
        plan_ms = id_to_ms[f"U{i}"]
        verify_cmds = [str(v) for v in plan_ms.get("verify", []) if str(v).strip()]
        if not verify_cmds:
            raise ValueError(f"Milestone `U{i}` is missing `verify` commands.")

        if not user_ms.verify:
            continue

        verify_text = "\n".join(verify_cmds).lower()
        for cond in user_ms.verify:
            keywords = _condition_keywords(cond)
            if not keywords:
                continue
            if not any(k in verify_text for k in keywords):
                raise ValueError(
                    f"Milestone `U{i}` verify commands do not appear to enforce idea condition: {cond!r}"
                )


def _safe_ms_id(ms_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", ms_id.strip())
    return safe or "M"


def _coerce_verify_cmd(raw: Any) -> str:
    if isinstance(raw, str):
        return raw.strip()
    if isinstance(raw, dict):
        if len(raw) == 1:
            k, v = next(iter(raw.items()))
            lhs = str(k).strip()
            rhs = str(v).strip()
            if lhs and rhs:
                return f"{lhs}: {rhs}"
            return lhs or rhs
        return " ".join(f"{k}: {v}" for k, v in raw.items()).strip()
    return str(raw).strip()


def _extract_verify_cmds(ms: dict[str, Any]) -> list[str]:
    raw_verify = ms.get("verify", [])
    items = raw_verify if isinstance(raw_verify, list) else [raw_verify]
    out: list[str] = []
    for item in items:
        cmd = _coerce_verify_cmd(item)
        if cmd:
            out.append(cmd)
    return out


def _reload_milestone(plan_path: Path, ms_id: str, fallback: dict[str, Any]) -> dict[str, Any]:
    if not plan_path.exists():
        return fallback
    try:
        plan = load_yaml(plan_path)
    except Exception:
        return fallback
    raw = plan.get("milestones", [])
    if not isinstance(raw, list):
        return fallback
    for item in raw:
        if not isinstance(item, dict):
            continue
        if str(item.get("id", "")).strip() == ms_id:
            return item
    return fallback


def auto_bundle(repo_root: Path, bundle_dir: Path, max_retries_per_milestone: int = 2) -> Path:
    """
    Returns run_dir where logs are written.
    """
    plan_path = bundle_dir / "plan.generated.yaml"
    # run_id for logs
    run_id = now_id()
    idea_slug = idea_slug_from_bundle(bundle_dir=bundle_dir, repo_root=repo_root, default="idea")
    run_dir = (repo_root / "runs" / f"{idea_slug}_auto_{run_id}")
    run_dir.mkdir(parents=True, exist_ok=True)
    readonly_targets = readonly_targets_from_bundle_meta(bundle_dir=bundle_dir, repo_root=repo_root)
    validate_readonly_targets(readonly_targets)

    events_jsonl = run_dir / "codex.events.jsonl"
    progress_log = run_dir / "codex.progress.log"

    base_prompt = _read_prompt(bundle_dir)
    phase_a_prompt = _phase_a_prompt(base_prompt, bundle_dir)

    # Phase A: create/repair plan until it validates.
    _run_codex_exec_guarded(
        phase_a_prompt,
        repo_root,
        events_jsonl,
        progress_log,
        full_auto=True,
        label="phase_a_init",
        readonly_targets=readonly_targets,
    )

    idea_milestones = _load_idea_milestones(bundle_dir, repo_root)

    milestones: list[dict[str, Any]] | None = None
    for attempt in range(max_retries_per_milestone + 1):
        if not plan_path.exists():
            if attempt >= max_retries_per_milestone:
                raise RuntimeError(f"plan.generated.yaml is missing at {plan_path}.")
            prompt = _append_feedback(
                phase_a_prompt,
                f"plan.generated.yaml is missing at {plan_path}. Create it.",
            )
            _run_codex_exec_guarded(
                prompt,
                repo_root,
                events_jsonl,
                progress_log,
                full_auto=True,
                label=f"phase_a_missing_plan_retry{attempt + 1}",
                readonly_targets=readonly_targets,
            )
            continue

        plan = load_yaml(plan_path)
        try:
            _validate_user_milestones(plan, idea_milestones)
        except Exception as e:
            if attempt >= max_retries_per_milestone:
                raise RuntimeError(f"Plan milestone validation failed: {e}") from e
            prompt = _append_feedback(
                phase_a_prompt,
                "plan.generated.yaml milestone validation failed:\n"
                + str(e)
                + "\nFix ONLY milestone structure and verify commands.",
            )
            _run_codex_exec_guarded(
                prompt,
                repo_root,
                events_jsonl,
                progress_log,
                full_auto=True,
                label=f"phase_a_validation_retry{attempt + 1}",
                readonly_targets=readonly_targets,
            )
            continue

        raw = plan.get("milestones", None)
        if not raw:
            milestones = [
                {
                    "id": "M_minimal",
                    "goal": "Make run succeed",
                    "verify": [
                        f"mini-fars run --bundle {bundle_dir}",
                        f"mini-fars check --bundle {bundle_dir}",
                    ],
                },
            ]
        else:
            milestones = list(raw)
        break

    if milestones is None:
        raise RuntimeError("Failed to load milestones from plan.generated.yaml.")

    # Execute milestone loop
    for idx, ms in enumerate(milestones, start=1):
        ms_id = str(ms.get("id", "M"))
        ms_current = _reload_milestone(plan_path, ms_id=ms_id, fallback=ms)
        ms_prompt = _milestone_prompt(base_prompt, ms_current, idx=idx, total=len(milestones))
        verify_cmds = _extract_verify_cmds(ms_current)
        if not verify_cmds:
            continue

        _run_codex_exec_guarded(
            ms_prompt,
            repo_root,
            events_jsonl,
            progress_log,
            full_auto=True,
            label=f"milestone_{ms_id}_attempt0",
            readonly_targets=readonly_targets,
        )

        for attempt in range(max_retries_per_milestone + 1):
            ms_current = _reload_milestone(plan_path, ms_id=ms_id, fallback=ms_current)
            verify_cmds = _extract_verify_cmds(ms_current)
            if not verify_cmds:
                failures = [f"Milestone {ms_id} has no runnable verify commands."]
                (run_dir / f"verify_{_safe_ms_id(ms_id)}_{attempt}.log").write_text(
                    "\n".join(failures) + "\n",
                    encoding="utf-8",
                )
                if attempt >= max_retries_per_milestone:
                    raise RuntimeError(f"Milestone {ms_id} failed after retries. See {run_dir}.")
                prompt = _append_feedback(
                    _milestone_prompt(base_prompt, ms_current, idx=idx, total=len(milestones)),
                    failures[0],
                )
                _run_codex_exec_guarded(
                    prompt,
                    repo_root,
                    events_jsonl,
                    progress_log,
                    full_auto=True,
                    label=f"milestone_{ms_id}_retry{attempt + 1}",
                    readonly_targets=readonly_targets,
                )
                continue

            # verify
            failures: list[str] = []
            verify_chunks: list[str] = []
            for vcmd in verify_cmds:
                rc, out = _run_cmd_guarded(
                    vcmd,
                    cwd=repo_root,
                    timeout_sec=120,
                    readonly_targets=readonly_targets,
                )  # keep small, per verify
                verify_chunks.append(f"$ {vcmd}\n(exit {rc})\n{out}")
                if rc != 0:
                    failures.append(f"$ {vcmd}\n(exit {rc})\n{out}")
            (run_dir / f"verify_{_safe_ms_id(ms_id)}_{attempt}.log").write_text(
                "\n\n".join(verify_chunks) + ("\n" if verify_chunks else ""),
                encoding="utf-8",
            )

            if not failures:
                break  # milestone passed

            if attempt >= max_retries_per_milestone:
                raise RuntimeError(f"Milestone {ms_id} failed after retries. See {run_dir}.")

            hint = str(ms_current.get("retry_hint", "")).strip()
            feedback = f"Milestone {ms_id} failed.\n" + ("\n\n".join(failures))
            if hint:
                feedback += "\n\nRetry hint:\n" + hint

            prompt = _append_feedback(
                _milestone_prompt(base_prompt, ms_current, idx=idx, total=len(milestones)),
                feedback,
            )
            _run_codex_exec_guarded(
                prompt,
                repo_root,
                events_jsonl,
                progress_log,
                full_auto=True,
                label=f"milestone_{ms_id}_retry{attempt + 1}",
                readonly_targets=readonly_targets,
            )

    return run_dir
