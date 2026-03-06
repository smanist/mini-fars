from __future__ import annotations

from dataclasses import dataclass, field
import re


@dataclass
class IdeaMilestone:
    title: str
    goal: str | None = None
    depends_on: str | None = None
    deliverables: str | None = None
    verify: list[str] = field(default_factory=list)


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def _parse_heading(line: str) -> tuple[int, str] | None:
    m = _HEADING_RE.match(line.strip())
    if not m:
        return None
    return len(m.group(1)), m.group(2).strip()


def _extract_section(lines: list[str], section_name: str) -> tuple[int, list[str]] | None:
    section_start = None
    section_level = None
    name_lc = section_name.strip().lower()

    for i, line in enumerate(lines):
        h = _parse_heading(line)
        if not h:
            continue
        level, text = h
        if text.lower() == name_lc:
            section_start = i + 1
            section_level = level
            break

    if section_start is None or section_level is None:
        return None

    section_end = len(lines)
    for i in range(section_start, len(lines)):
        h = _parse_heading(lines[i])
        if not h:
            continue
        level, _ = h
        if level <= section_level:
            section_end = i
            break

    return section_level, lines[section_start:section_end]


def extract_idea_milestones(idea_text: str) -> list[IdeaMilestone]:
    """
    Parse markdown milestones from an idea file.

    Expected shape:
    - ## Milestones
      - ### <milestone title>
        - **Goal:** ...
        - **Depends on:** ...
        - **Deliverables:** ...
        - **Verify:**
          - ...
    """
    lines = idea_text.splitlines()
    section = _extract_section(lines, "Milestones")
    if section is None:
        return []

    section_level, section_lines = section
    milestone_level = section_level + 1

    blocks: list[tuple[str, list[str]]] = []
    current_title: str | None = None
    current_lines: list[str] = []

    for line in section_lines:
        h = _parse_heading(line)
        if h and h[0] == milestone_level:
            if current_title is not None:
                blocks.append((current_title, current_lines))
            current_title = h[1]
            current_lines = []
            continue
        if current_title is not None:
            current_lines.append(line)

    if current_title is not None:
        blocks.append((current_title, current_lines))

    milestones: list[IdeaMilestone] = []
    for title, block in blocks:
        ms = IdeaMilestone(title=title)

        in_verify = False
        for raw in block:
            line = raw.strip()
            if not line:
                if in_verify:
                    continue
                continue

            if line.startswith("**Goal:**"):
                ms.goal = line[len("**Goal:**") :].strip()
                in_verify = False
                continue
            if line.startswith("**Depends on:**"):
                ms.depends_on = line[len("**Depends on:**") :].strip()
                in_verify = False
                continue
            if line.startswith("**Deliverables:**"):
                ms.deliverables = line[len("**Deliverables:**") :].strip()
                in_verify = False
                continue
            if line.startswith("**Verify:**"):
                in_verify = True
                continue

            if in_verify and line.startswith("- "):
                ms.verify.append(line[2:].strip())
                continue

            if in_verify and not line.startswith("- "):
                in_verify = False

        milestones.append(ms)

    return milestones


def _strip_optional_backticks(text: str) -> str:
    s = text.strip()
    if len(s) >= 2 and s.startswith("`") and s.endswith("`"):
        return s[1:-1].strip()
    return s


def extract_support_resources(idea_text: str) -> list[str]:
    """
    Parse optional markdown support resources from an idea file.

    Expected shape:
    - ## Support Resources
      - path/to/file_or_dir
      - `optional/backtick/wrapped/path`
    """
    lines = idea_text.splitlines()
    section = _extract_section(lines, "Support Resources")
    if section is None:
        return []

    _, section_lines = section
    resources: list[str] = []

    for raw in section_lines:
        line = raw.strip()
        if not line:
            continue
        if not line.startswith("- "):
            continue
        value = _strip_optional_backticks(line[2:].strip())
        if value:
            resources.append(value)

    if not resources:
        raise ValueError(
            "Support Resources section is present but has no valid bullet path entries."
        )
    return resources
