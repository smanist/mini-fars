from __future__ import annotations

import json
import os
from pathlib import Path

from minifars.auto import (
    _coerce_verify_cmd,
    _collect_progress_from_events,
    _extract_verify_cmds,
    _progress_line_from_event,
    _reload_milestone,
    _validate_user_milestones,
)
from minifars.bundles import build_prompt
from minifars.checks import latest_run_dir
from minifars.idea_milestones import extract_idea_milestones
from minifars.runner import _build_run_env, _font_cache_ready
from minifars.utils import idea_slug_from_bundle


IDEA_WITH_MILESTONES = """# Title: Example

## Milestones
### M1: Solver correctness
**Goal:** Build a solver.
**Verify:**
- residual_inf <= 1e-10
- max_error <= 1e-4

### M2: Convergence
**Depends on:** M1
**Goal:** Verify second-order convergence.
**Verify:**
- p_est >= 1.8
"""


def test_extract_idea_milestones_parses_markdown() -> None:
    milestones = extract_idea_milestones(IDEA_WITH_MILESTONES)
    assert len(milestones) == 2
    assert milestones[0].title == "M1: Solver correctness"
    assert milestones[0].goal == "Build a solver."
    assert milestones[0].verify == ["residual_inf <= 1e-10", "max_error <= 1e-4"]
    assert milestones[1].depends_on == "M1"
    assert milestones[1].verify == ["p_est >= 1.8"]


def test_build_prompt_requires_u_milestones(tmp_path) -> None:
    prompt = build_prompt(
        repo_root=tmp_path,
        idea_text=IDEA_WITH_MILESTONES,
        bundle_rel="bundles/2026-03-05_104148",
    )
    assert "The user idea includes problem-specific milestones; these are REQUIRED." in prompt
    assert "Then add exactly one milestone per user milestone using IDs `U1`, `U2`, ... in user order." in prompt
    assert "U1  (maps to user milestone: M1: Solver correctness)" in prompt
    assert "U2  (maps to user milestone: M2: Convergence)" in prompt


def test_build_prompt_includes_idea_prefixed_run_output_paths(tmp_path) -> None:
    prompt = build_prompt(
        repo_root=tmp_path,
        idea_text=IDEA_WITH_MILESTONES,
        bundle_rel="bundles/2026-03-05_104148",
        idea_slug="heat_equation",
    )
    assert "heat_equation_run_" in prompt
    assert "runs/heat_equation_run_<timestamp>/metrics.json" in prompt


def test_validate_user_milestones_accepts_valid_mapping() -> None:
    idea_milestones = extract_idea_milestones(IDEA_WITH_MILESTONES)
    plan = {
        "milestones": [
            {"id": "M1_plan", "goal": "plan", "verify": ["python -c 'print(1)'"]},
            {
                "id": "U1",
                "goal": "solver correctness",
                "verify": [
                    "python -c \"assert m['residual_inf'] <= 1e-10; assert m['max_error'] <= 1e-4\""
                ],
            },
            {
                "id": "U2",
                "goal": "convergence",
                "verify": ["python -c \"assert m['p_est'] >= 1.8\""],
            },
        ]
    }
    _validate_user_milestones(plan, idea_milestones)


def test_validate_user_milestones_rejects_missing_u_ids() -> None:
    idea_milestones = extract_idea_milestones(IDEA_WITH_MILESTONES)
    plan = {
        "milestones": [
            {"id": "M1_plan", "goal": "plan", "verify": ["python -c 'print(1)'"]},
            {"id": "U1", "goal": "solver correctness", "verify": ["python -c \"assert 1\""]},
        ]
    }
    try:
        _validate_user_milestones(plan, idea_milestones)
    except ValueError as e:
        assert "Missing user-mapped milestone ids" in str(e)
        return
    raise AssertionError("Expected ValueError for missing U2 milestone")


def test_build_run_env_sets_writable_cache_dirs(tmp_path) -> None:
    env = _build_run_env(repo_root=tmp_path, env_map=None)
    mpl = env.get("MPLCONFIGDIR")
    xdg = env.get("XDG_CACHE_HOME")
    assert mpl is not None
    assert xdg is not None
    assert Path(mpl).is_dir()
    assert Path(xdg).is_dir()
    assert Path(xdg, "fontconfig").is_dir()


def test_font_cache_ready_detects_fontlist(tmp_path) -> None:
    mpl = tmp_path / "mpl"
    mpl.mkdir(parents=True, exist_ok=True)
    assert _font_cache_ready(mpl) is False
    (mpl / "fontlist-v390.json").write_text("{}", encoding="utf-8")
    assert _font_cache_ready(mpl) is True


def test_progress_line_from_event_formats_command_and_agent() -> None:
    started = _progress_line_from_event(
        {
            "type": "item.started",
            "item": {"id": "item_1", "type": "command_execution", "command": "echo hi"},
        }
    )
    done = _progress_line_from_event(
        {
            "type": "item.completed",
            "item": {"id": "item_1", "type": "command_execution", "command": "echo hi", "exit_code": 0},
        }
    )
    agent = _progress_line_from_event(
        {
            "type": "item.completed",
            "item": {"id": "item_2", "type": "agent_message", "text": "Status update"},
        }
    )
    assert started == "cmd.start id=item_1 cmd=echo hi"
    assert done == "cmd.done id=item_1 exit=0 cmd=echo hi"
    assert agent == "agent.msg id=item_2 text=Status update"


def test_collect_progress_from_events_reads_new_lines_only(tmp_path) -> None:
    events = tmp_path / "events.jsonl"
    head = {"type": "turn.started"}
    tail = {"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 2}}
    with events.open("w", encoding="utf-8") as f:
        f.write(json.dumps(head) + "\n")
        offset = f.tell()
        f.write("not-json\n")
        f.write(json.dumps(tail) + "\n")

    lines = _collect_progress_from_events(events, start_offset=offset)
    assert lines == ["turn.completed input_tokens=1 output_tokens=2"]


def test_idea_slug_from_bundle_uses_meta_slug(tmp_path) -> None:
    bundle = tmp_path / "bundles" / "2026-03-06_100000"
    bundle.mkdir(parents=True, exist_ok=True)
    meta = {
        "idea_path": "ideas/some_idea.md",
        "idea_slug": "Poisson 2D",
    }
    (bundle / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    assert idea_slug_from_bundle(bundle, repo_root=tmp_path) == "poisson_2d"


def test_latest_run_dir_prefers_newest_mtime_over_name(tmp_path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    older = runs / "zz_old_name"
    newer = runs / "aa_new_name"
    older.mkdir()
    newer.mkdir()
    os.utime(older, (1000, 1000))
    os.utime(newer, (2000, 2000))

    assert latest_run_dir(runs) == newer


def test_coerce_verify_cmd_recovers_single_key_dict_item() -> None:
    raw = {
        "python -c 'x=max(c, key=lambda p": "p.stat().st_mtime); print(x)'",
    }
    out = _coerce_verify_cmd(raw)
    assert out == "python -c 'x=max(c, key=lambda p: p.stat().st_mtime); print(x)'"


def test_extract_verify_cmds_handles_malformed_yaml_verify_item() -> None:
    ms = {
        "verify": [
            "mini-fars run --bundle bundles/123",
            {
                "python -c 'import pathlib; r=max(c, key=lambda p": "p.stat().st_mtime); print(r)'",
            },
        ]
    }
    cmds = _extract_verify_cmds(ms)
    assert cmds[0] == "mini-fars run --bundle bundles/123"
    assert "key=lambda p: p.stat().st_mtime" in cmds[1]


def test_reload_milestone_reads_latest_plan_version(tmp_path) -> None:
    plan_path = tmp_path / "plan.generated.yaml"
    plan_path.write_text(
        "milestones:\n"
        "  - id: U1\n"
        "    goal: first\n"
        "    verify:\n"
        "      - echo one\n",
        encoding="utf-8",
    )
    fallback = {"id": "U1", "goal": "fallback", "verify": ["echo fallback"]}
    ms1 = _reload_milestone(plan_path, ms_id="U1", fallback=fallback)
    assert ms1.get("goal") == "first"

    plan_path.write_text(
        "milestones:\n"
        "  - id: U1\n"
        "    goal: second\n"
        "    verify:\n"
        "      - echo two\n",
        encoding="utf-8",
    )
    ms2 = _reload_milestone(plan_path, ms_id="U1", fallback=fallback)
    assert ms2.get("goal") == "second"
