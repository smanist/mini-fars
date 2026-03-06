from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from minifars.auto import (
    _coerce_verify_cmd,
    _collect_progress_from_events,
    _extract_verify_cmds,
    _progress_line_from_event,
    _reload_milestone,
    _run_cmd_guarded,
    _validate_user_milestones,
)
from minifars.bundles import build_prompt, make_bundle
from minifars.checks import latest_run_dir
from minifars.cli import (
    _ensure_gitignore_entries,
    _run_codex_guarded,
    _venv_python_path,
    build_parser,
    init_target_repo,
    resolve_bundle_request,
)
from minifars.idea_milestones import extract_idea_milestones, extract_support_resources
from minifars.runner import _build_run_env, _font_cache_ready, run_bundle
from minifars.utils import RUN_META_FILENAME, idea_slug_from_bundle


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

IDEA_WITH_SUPPORT = """# Title: Support Demo

## Support Resources
- data/input.csv
- `../shared/notes.md`

## Milestones
### M1: smoke
**Goal:** Run a smoke check.
"""


def test_extract_idea_milestones_parses_markdown() -> None:
    milestones = extract_idea_milestones(IDEA_WITH_MILESTONES)
    assert len(milestones) == 2
    assert milestones[0].title == "M1: Solver correctness"
    assert milestones[0].goal == "Build a solver."
    assert milestones[0].verify == ["residual_inf <= 1e-10", "max_error <= 1e-4"]
    assert milestones[1].depends_on == "M1"
    assert milestones[1].verify == ["p_est >= 1.8"]


def test_extract_support_resources_parses_bullets_and_backticks() -> None:
    resources = extract_support_resources(IDEA_WITH_SUPPORT)
    assert resources == ["data/input.csv", "../shared/notes.md"]


def test_extract_support_resources_rejects_present_but_empty_section() -> None:
    idea = "# T\n\n## Support Resources\nnot-a-bullet\n"
    try:
        extract_support_resources(idea)
    except ValueError as e:
        assert "Support Resources section is present but has no valid bullet path entries." in str(e)
        return
    raise AssertionError("Expected ValueError for malformed support resources section")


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


def test_build_prompt_scopes_allowed_paths_by_impl_root(tmp_path) -> None:
    prompt = build_prompt(
        repo_root=tmp_path,
        idea_text=IDEA_WITH_MILESTONES,
        bundle_rel="bundles/2026-03-05_104148",
        idea_slug="heat_equation",
        impl_root_rel="experiments/heat_equation",
    )
    assert "- experiments/heat_equation/**" in prompt
    assert "Put all new/changed implementation files under: `experiments/heat_equation`" in prompt
    assert "run.command MUST consume the generated plan file at `bundles/2026-03-05_104148/plan.generated.yaml`" in prompt


def test_build_prompt_extension_allows_import_but_forbids_parent_overwrite(tmp_path) -> None:
    prompt = build_prompt(
        repo_root=tmp_path,
        idea_text=IDEA_WITH_MILESTONES,
        bundle_rel="bundles/2026-03-05_104148",
        idea_slug="idea_b",
        extension_context={
            "parent_bundle": "bundles/A001",
            "parent_run_dir": "runs/idea_a_run_2026",
            "parent_idea_slug": "idea_a",
        },
    )
    assert "You MAY read files from the parent run outputs." in prompt
    assert "You MUST keep new/changed implementation files under `.`." in prompt


def test_build_prompt_includes_support_resources_readonly_section(tmp_path) -> None:
    prompt = build_prompt(
        repo_root=tmp_path,
        idea_text=IDEA_WITH_MILESTONES,
        bundle_rel="bundles/2026-03-05_104148",
        support_paths=["support/data.csv", "/tmp/shared/derivation.md"],
    )
    assert "## Support Resources (read-only)" in prompt
    assert "- `support/data.csv`" in prompt
    assert "- `/tmp/shared/derivation.md`" in prompt
    assert "You MUST NOT modify, delete, or rename any support resource path listed above." in prompt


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


def _write_valid_parent_run(run_dir: Path) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "metrics.json").write_text(json.dumps({"score": 1.0}), encoding="utf-8")
    (run_dir / "report.md").write_text("# report\n", encoding="utf-8")


def _write_parent_bundle(repo_root: Path, bundle_id: str, idea_slug: str = "idea_a") -> Path:
    bdir = repo_root / "bundles" / bundle_id
    bdir.mkdir(parents=True, exist_ok=True)
    (bdir / "meta.json").write_text(
        json.dumps(
            {
                "bundle_id": bundle_id,
                "idea_path": str(repo_root / "ideas" / f"{idea_slug}.md"),
                "idea_slug": idea_slug,
                "bundle_dir": f"bundles/{bundle_id}",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (bdir / "plan.generated.yaml").write_text(
        "artifacts:\n"
        "  runs_dir: runs\n"
        "  required_files:\n"
        "    - metrics.json\n"
        "    - report.md\n"
        "  optional_globs:\n"
        "    - figures/*.png\n",
        encoding="utf-8",
    )
    return bdir


def test_bundle_parser_extend_and_idea_are_mutually_exclusive() -> None:
    parser = build_parser()
    try:
        parser.parse_args(["bundle", "--idea", "a.md", "--extend", "b.md"])
    except SystemExit as e:
        assert e.code != 0
        return
    raise AssertionError("Expected parser failure for mutually exclusive --idea/--extend")


def test_parser_accepts_repo_flag_for_all_subcommands() -> None:
    parser = build_parser()
    parser.parse_args(["init", "--repo", "/tmp/r"])
    parser.parse_args(["bundle", "--repo", "/tmp/r", "--idea", "ideas/i.md"])
    parser.parse_args(["auto", "--repo", "/tmp/r", "--bundle", "bundles/B001"])
    parser.parse_args(["codex", "--repo", "/tmp/r", "--bundle", "bundles/B001"])
    parser.parse_args(["run", "--repo", "/tmp/r", "--bundle", "bundles/B001"])
    parser.parse_args(["check", "--repo", "/tmp/r", "--bundle", "bundles/B001"])


def test_ensure_gitignore_entries_is_idempotent(tmp_path) -> None:
    gitignore = tmp_path / ".gitignore"
    gitignore.write_text(".venv/\n", encoding="utf-8")
    added1 = _ensure_gitignore_entries(gitignore, [".venv/", "runs/", "bundles/"])
    added2 = _ensure_gitignore_entries(gitignore, [".venv/", "runs/", "bundles/"])
    content = gitignore.read_text(encoding="utf-8")
    assert added1 == ["runs/", "bundles/"]
    assert added2 == []
    assert ".venv/" in content
    assert "runs/" in content
    assert "bundles/" in content


def test_init_target_repo_performs_steps_when_missing(tmp_path) -> None:
    repo_root = tmp_path / "target_repo"
    repo_root.mkdir(parents=True, exist_ok=True)

    calls: list[list[str]] = []

    def _fake_run_checked(cmd: list[str], cwd: Path) -> None:
        calls.append(cmd)
        if len(cmd) >= 4 and cmd[1:3] == ["-m", "venv"]:
            vpy = _venv_python_path(repo_root)
            vpy.parent.mkdir(parents=True, exist_ok=True)
            vpy.write_text("", encoding="utf-8")
        if cmd[:2] == ["git", "init"]:
            (repo_root / ".git").mkdir(parents=True, exist_ok=True)

    with mock.patch("minifars.cli._run_checked", side_effect=_fake_run_checked):
        with mock.patch("minifars.cli.subprocess.run", return_value=subprocess.CompletedProcess(args=[], returncode=1)):
            init_target_repo(repo_root)

    rendered = [" ".join(c) for c in calls]
    assert any(c[:2] == ["git", "init"] for c in calls)
    assert any("-m venv" in line for line in rendered)
    assert any("-m pip install matplotlib" in line for line in rendered)
    assert any("matplotlib.use('Agg')" in line for line in rendered)
    gitignore = (repo_root / ".gitignore").read_text(encoding="utf-8")
    assert ".venv/" in gitignore
    assert "runs/" in gitignore
    assert "bundles/" in gitignore


def test_resolve_bundle_request_requires_from_bundle_with_extend() -> None:
    parser = build_parser()
    ns = parser.parse_args(["bundle", "--extend", "idea_b.md"])
    try:
        resolve_bundle_request(ns, repo_root=Path("/tmp/repo"))
    except SystemExit as e:
        assert "--from-bundle is required with --extend." in str(e)
        return
    raise AssertionError("Expected SystemExit for missing --from-bundle")


def test_resolve_bundle_request_resolves_all_relative_paths_against_repo(tmp_path) -> None:
    repo_root = tmp_path / "target_repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    parser = build_parser()
    ns = parser.parse_args(
        [
            "bundle",
            "--repo",
            str(repo_root),
            "--extend",
            "ideas/idea_b.md",
            "--from-bundle",
            "bundles/A001",
            "--from-run",
            "runs/idea_a_run_01",
            "--impl-root",
            "experiments/idea_b",
        ]
    )
    idea_path, from_bundle, from_run, impl_root = resolve_bundle_request(ns, repo_root=repo_root)
    assert idea_path == repo_root / "ideas" / "idea_b.md"
    assert from_bundle == repo_root / "bundles" / "A001"
    assert from_run == repo_root / "runs" / "idea_a_run_01"
    assert impl_root == repo_root / "experiments" / "idea_b"


def test_make_bundle_rejects_impl_root_outside_repo(tmp_path) -> None:
    repo_root = tmp_path / "target_repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    (repo_root / "ideas").mkdir(parents=True, exist_ok=True)
    idea_path = repo_root / "ideas" / "idea.md"
    idea_path.write_text("# Title: X\n", encoding="utf-8")
    try:
        make_bundle(
            repo_root=repo_root,
            idea_path=idea_path,
            bundles_root=repo_root / "bundles",
            impl_root=Path("../outside"),
        )
    except ValueError as e:
        assert "--impl-root must resolve inside target repo" in str(e)
        return
    raise AssertionError("Expected ValueError for impl_root outside repo")


def test_make_bundle_accepts_absolute_external_idea_path(tmp_path) -> None:
    repo_root = tmp_path / "target_repo"
    repo_root.mkdir(parents=True, exist_ok=True)
    external_idea = tmp_path / "external_idea.md"
    external_idea.write_text("# Title: External\n", encoding="utf-8")
    out = make_bundle(
        repo_root=repo_root,
        idea_path=external_idea.resolve(),
        bundles_root=repo_root / "bundles",
    )
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    assert meta["idea_path"] == str(external_idea.resolve())


def test_make_bundle_records_impl_root_and_constraints_prompt(tmp_path) -> None:
    repo_root = tmp_path
    (repo_root / "ideas").mkdir(parents=True, exist_ok=True)
    idea_path = repo_root / "ideas" / "idea_impl_root.md"
    idea_path.write_text("# Title: Impl root\n", encoding="utf-8")
    out = make_bundle(
        repo_root=repo_root,
        idea_path=idea_path,
        bundles_root=repo_root / "bundles",
        impl_root=Path("experiments/idea_x"),
    )
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    prompt = (out / "prompt.md").read_text(encoding="utf-8")
    assert meta["impl_root"] == "experiments/idea_x"
    assert "- experiments/idea_x/**" in prompt
    assert "Put all new/changed implementation files under: `experiments/idea_x`" in prompt


def test_make_bundle_extension_prefers_tagged_parent_run(tmp_path) -> None:
    repo_root = tmp_path
    (repo_root / "ideas").mkdir(parents=True, exist_ok=True)
    (repo_root / "ideas" / "idea_b.md").write_text("# Title: B\n", encoding="utf-8")
    parent_bundle = _write_parent_bundle(repo_root, "A001", idea_slug="idea_a")
    runs = repo_root / "runs"
    tagged = runs / "idea_a_run_tagged"
    legacy_newer = runs / "idea_a_run_newer"
    _write_valid_parent_run(tagged)
    _write_valid_parent_run(legacy_newer)
    (tagged / RUN_META_FILENAME).write_text(
        json.dumps({"bundle_id": "A001", "bundle_dir": "bundles/A001"}, indent=2) + "\n",
        encoding="utf-8",
    )
    os.utime(tagged, (1000, 1000))
    os.utime(legacy_newer, (2000, 2000))

    out = make_bundle(
        repo_root=repo_root,
        idea_path=repo_root / "ideas" / "idea_b.md",
        bundles_root=repo_root / "bundles",
        extend_from_bundle=parent_bundle,
    )
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    prompt = (out / "prompt.md").read_text(encoding="utf-8")

    assert meta["is_extension"] is True
    assert meta["parent_bundle"] == "bundles/A001"
    assert meta["parent_bundle_id"] == "A001"
    assert meta["parent_run_dir"] == "runs/idea_a_run_tagged"
    assert "## Extension Context" in prompt
    assert "Parent run (default reference): `runs/idea_a_run_tagged`" in prompt
    assert "MUST NOT modify, delete, or rename anything under the parent run directory." in prompt
    assert "You MUST keep new/changed implementation files under `.`." in prompt


def test_make_bundle_extension_fails_without_valid_parent_run(tmp_path) -> None:
    repo_root = tmp_path
    (repo_root / "ideas").mkdir(parents=True, exist_ok=True)
    (repo_root / "ideas" / "idea_b.md").write_text("# Title: B\n", encoding="utf-8")
    parent_bundle = _write_parent_bundle(repo_root, "A002", idea_slug="idea_a")
    (repo_root / "runs").mkdir(parents=True, exist_ok=True)

    try:
        make_bundle(
            repo_root=repo_root,
            idea_path=repo_root / "ideas" / "idea_b.md",
            bundles_root=repo_root / "bundles",
            extend_from_bundle=parent_bundle,
        )
    except RuntimeError as e:
        assert "No valid completed runs found for parent bundle" in str(e)
        return
    raise AssertionError("Expected RuntimeError for missing valid parent run")


def test_make_bundle_extension_from_run_override(tmp_path) -> None:
    repo_root = tmp_path
    (repo_root / "ideas").mkdir(parents=True, exist_ok=True)
    (repo_root / "ideas" / "idea_b.md").write_text("# Title: B\n", encoding="utf-8")
    parent_bundle = _write_parent_bundle(repo_root, "A003", idea_slug="idea_a")
    override_run = repo_root / "runs" / "manual_override"
    _write_valid_parent_run(override_run)

    out = make_bundle(
        repo_root=repo_root,
        idea_path=repo_root / "ideas" / "idea_b.md",
        bundles_root=repo_root / "bundles",
        extend_from_bundle=parent_bundle,
        extend_from_run=override_run,
    )
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    assert meta["parent_run_dir"] == "runs/manual_override"


def test_make_bundle_collects_support_paths_from_idea_section(tmp_path) -> None:
    repo_root = tmp_path
    idea_dir = repo_root / "ideas"
    idea_dir.mkdir(parents=True, exist_ok=True)
    (idea_dir / "data").mkdir(parents=True, exist_ok=True)
    (idea_dir / "data" / "input.csv").write_text("x\n1\n", encoding="utf-8")
    external = repo_root.parent / "support_external_notes.md"
    external.write_text("# notes\n", encoding="utf-8")
    idea = (
        "# Title: With support\n\n"
        "## Support Resources\n"
        "- data/input.csv\n"
        "- ../../support_external_notes.md\n"
    )
    idea_path = idea_dir / "idea_support.md"
    idea_path.write_text(idea, encoding="utf-8")

    out = make_bundle(
        repo_root=repo_root,
        idea_path=idea_path,
        bundles_root=repo_root / "bundles",
    )
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    prompt = (out / "prompt.md").read_text(encoding="utf-8")

    assert meta["impl_root"] == "."
    assert meta["support_paths"][0] == "ideas/data/input.csv"
    assert Path(meta["support_paths"][1]).is_absolute()
    assert "## Support Resources (read-only)" in prompt
    assert "`ideas/data/input.csv`" in prompt
    assert f"`{external.resolve()}`" in prompt


def test_make_bundle_fails_fast_when_support_path_missing(tmp_path) -> None:
    repo_root = tmp_path
    idea_dir = repo_root / "ideas"
    idea_dir.mkdir(parents=True, exist_ok=True)
    idea_path = idea_dir / "idea_support_missing.md"
    idea_path.write_text(
        "# Title: Missing support\n\n"
        "## Support Resources\n"
        "- data/does_not_exist.csv\n",
        encoding="utf-8",
    )

    try:
        make_bundle(
            repo_root=repo_root,
            idea_path=idea_path,
            bundles_root=repo_root / "bundles",
        )
    except FileNotFoundError as e:
        assert "Support resource does not exist" in str(e)
        return
    raise AssertionError("Expected FileNotFoundError for missing support resource")


def test_run_bundle_writes_run_meta_for_new_run_dir(tmp_path) -> None:
    repo_root = tmp_path
    bundle = repo_root / "bundles" / "B100"
    bundle.mkdir(parents=True, exist_ok=True)
    (bundle / "meta.json").write_text(
        json.dumps(
            {
                "bundle_id": "B100",
                "bundle_dir": "bundles/B100",
                "idea_slug": "idea_b",
                "idea_path": "ideas/idea_b.md",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (bundle / "plan.generated.yaml").write_text(
        "run:\n"
        "  walltime_minutes: 1\n"
        "  command: >-\n"
        f"    {sys.executable} -c \"from pathlib import Path; d=Path('runs/idea_b_run_test'); d.mkdir(parents=True, exist_ok=True); (d/'metrics.json').write_text('{{\\\"score\\\":1.0}}', encoding='utf-8'); (d/'report.md').write_text('ok', encoding='utf-8')\"\n"
        "artifacts:\n"
        "  runs_dir: runs\n"
        "  required_files:\n"
        "    - metrics.json\n"
        "    - report.md\n",
        encoding="utf-8",
    )
    run_bundle(repo_root=repo_root, bundle_dir=bundle)
    run_meta = repo_root / "runs" / "idea_b_run_test" / RUN_META_FILENAME
    assert run_meta.exists()
    payload = json.loads(run_meta.read_text(encoding="utf-8"))
    assert payload["bundle_id"] == "B100"
    assert payload["bundle_dir"] == "bundles/B100"


def test_run_bundle_readonly_parent_guard_blocks_mutation(tmp_path) -> None:
    repo_root = tmp_path
    parent_run = repo_root / "runs" / "idea_a_run_parent"
    _write_valid_parent_run(parent_run)
    bundle = repo_root / "bundles" / "B200"
    bundle.mkdir(parents=True, exist_ok=True)
    (bundle / "meta.json").write_text(
        json.dumps(
            {
                "bundle_id": "B200",
                "bundle_dir": "bundles/B200",
                "idea_slug": "idea_b",
                "idea_path": "ideas/idea_b.md",
                "is_extension": True,
                "parent_run_dir": "runs/idea_a_run_parent",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (bundle / "plan.generated.yaml").write_text(
        "run:\n"
        "  walltime_minutes: 1\n"
        "  command: >-\n"
        f"    {sys.executable} -c \"from pathlib import Path; Path('runs/idea_a_run_parent/metrics.json').write_text('{{\\\"score\\\":2.0}}', encoding='utf-8')\"\n",
        encoding="utf-8",
    )

    try:
        run_bundle(repo_root=repo_root, bundle_dir=bundle)
    except RuntimeError as e:
        assert "Read-only resources were modified" in str(e)
        return
    raise AssertionError("Expected parent read-only guard failure")


def test_run_bundle_readonly_support_file_guard_blocks_mutation(tmp_path) -> None:
    repo_root = tmp_path
    support_file = repo_root / "support.txt"
    support_file.write_text("v1\n", encoding="utf-8")
    bundle = repo_root / "bundles" / "B201"
    bundle.mkdir(parents=True, exist_ok=True)
    (bundle / "meta.json").write_text(
        json.dumps(
            {
                "bundle_id": "B201",
                "bundle_dir": "bundles/B201",
                "idea_slug": "idea_b",
                "idea_path": "ideas/idea_b.md",
                "support_paths": ["support.txt"],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (bundle / "plan.generated.yaml").write_text(
        "run:\n"
        "  walltime_minutes: 1\n"
        "  command: >-\n"
        f"    {sys.executable} -c \"from pathlib import Path; Path('support.txt').write_text('mutated', encoding='utf-8')\"\n",
        encoding="utf-8",
    )

    try:
        run_bundle(repo_root=repo_root, bundle_dir=bundle)
    except RuntimeError as e:
        assert "Read-only resources were modified" in str(e)
        return
    raise AssertionError("Expected support file read-only guard failure")


def test_run_cmd_guarded_blocks_parent_run_mutation(tmp_path) -> None:
    parent_run = tmp_path / "runs" / "parent"
    _write_valid_parent_run(parent_run)
    cmd = (
        f"{sys.executable} -c \"from pathlib import Path; "
        "Path('runs/parent/report.md').write_text('mutated', encoding='utf-8')\""
    )
    try:
        _run_cmd_guarded(cmd, cwd=tmp_path, timeout_sec=10, parent_run_dir=parent_run)
    except RuntimeError as e:
        assert "Read-only resources were modified during verify command" in str(e)
        return
    raise AssertionError("Expected parent read-only guard failure in auto verify command")


def test_run_cmd_guarded_blocks_support_directory_mutation(tmp_path) -> None:
    support_dir = tmp_path / "support"
    support_dir.mkdir(parents=True, exist_ok=True)
    (support_dir / "data.txt").write_text("a\n", encoding="utf-8")
    cmd = (
        f"{sys.executable} -c \"from pathlib import Path; "
        "Path('support/data.txt').write_text('b', encoding='utf-8')\""
    )
    try:
        _run_cmd_guarded(cmd, cwd=tmp_path, timeout_sec=10, readonly_targets=[support_dir])
    except RuntimeError as e:
        assert "Read-only resources were modified during verify command" in str(e)
        return
    raise AssertionError("Expected support directory read-only guard failure")


def test_run_cmd_guarded_allows_read_only_access(tmp_path) -> None:
    support_file = tmp_path / "support.txt"
    support_file.write_text("v1\n", encoding="utf-8")
    cmd = f"{sys.executable} -c \"from pathlib import Path; print(Path('support.txt').read_text())\""
    rc, _out = _run_cmd_guarded(cmd, cwd=tmp_path, timeout_sec=10, readonly_targets=[support_file])
    assert rc == 0


def test_run_codex_guarded_blocks_support_mutation(tmp_path) -> None:
    repo_root = tmp_path
    bundle = repo_root / "bundles" / "C001"
    bundle.mkdir(parents=True, exist_ok=True)
    support_file = repo_root / "support.txt"
    support_file.write_text("v1\n", encoding="utf-8")
    prompt_path = bundle / "prompt.md"
    prompt_path.write_text("prompt\n", encoding="utf-8")
    (bundle / "meta.json").write_text(
        json.dumps(
            {
                "bundle_id": "C001",
                "bundle_dir": "bundles/C001",
                "idea_slug": "idea_c",
                "idea_path": "ideas/idea_c.md",
                "support_paths": ["support.txt"],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    def _fake_run_codex(prompt_path: Path, repo_root: Path, full_auto: bool = True) -> None:
        Path(repo_root / "support.txt").write_text("mutated\n", encoding="utf-8")

    with mock.patch("minifars.cli._run_codex", side_effect=_fake_run_codex):
        try:
            _run_codex_guarded(prompt_path=prompt_path, repo_root=repo_root, bundle_dir=bundle, full_auto=True)
        except RuntimeError as e:
            assert "Read-only resources were modified during `mini-fars codex`" in str(e)
            return
    raise AssertionError("Expected codex read-only guard failure for support mutation")
