from __future__ import annotations
import subprocess
from pathlib import Path

def apply_patch(diff_text: str, repo_root: Path) -> None:
    diff_text = diff_text.strip()
    if not diff_text:
        return
    p = subprocess.run(
        ["git", "apply", "--whitespace=nowarn", "-"],
        input=diff_text.encode("utf-8"),
        cwd=str(repo_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if p.returncode != 0:
        raise RuntimeError(f"git apply failed:\n{p.stderr.decode('utf-8', errors='replace')}")
