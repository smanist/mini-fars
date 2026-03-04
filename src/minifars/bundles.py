from __future__ import annotations
from pathlib import Path
from typing import Dict, Any
import json
from .utils import now_id

EXCLUDE_DIRS = {".venv", "__pycache__", "runs", "bundles", ".git"}

def make_bundle_dir(repo_root: Path, bundles_root: Path) -> Path:
    bid = now_id()
    bdir = bundles_root / bid
    bdir.mkdir(parents=True, exist_ok=False)
    return bdir

def list_repo_files(repo_root: Path) -> list[str]:
    out = []
    for p in sorted(repo_root.rglob("*")):
        rel = p.relative_to(repo_root)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if p.is_file():
            out.append(str(rel))
    return out

def read_text(repo_root: Path, rel: str) -> str:
    return (repo_root / rel).read_text(encoding="utf-8")

def write_meta(bundle_dir: Path, meta: Dict[str, Any]) -> None:
    (bundle_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
