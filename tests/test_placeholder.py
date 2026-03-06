from __future__ import annotations

import json
from pathlib import Path

from minifars.auto import (
    _collect_progress_from_events,
    _progress_line_from_event,
    _validate_user_milestones,
)
from minifars.bundles import build_prompt
from minifars.idea_milestones import extract_idea_milestones
from minifars.runner import _build_run_env, _font_cache_ready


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
