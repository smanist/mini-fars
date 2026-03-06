from __future__ import annotations
import json
import re
import time
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict
import yaml

_SLUG_PART_RE = re.compile(r"[^A-Za-z0-9]+")
RUN_META_FILENAME = "run.meta.json"

def load_yaml(path: str | Path) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

def save_text(s: str, path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(s)

def save_json(obj: Any, path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)


def slug_component(text: str, default: str = "idea", max_len: int = 48) -> str:
    slug = _SLUG_PART_RE.sub("_", text.strip().lower()).strip("_")
    if max_len > 0:
        slug = slug[:max_len].strip("_")
    if slug:
        return slug
    fallback = _SLUG_PART_RE.sub("_", default.strip().lower()).strip("_")
    return fallback or "idea"


def load_bundle_meta(bundle_dir: str | Path) -> Dict[str, Any]:
    meta_path = Path(bundle_dir) / "meta.json"
    if not meta_path.exists():
        return {}
    try:
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(raw, dict):
        return {}
    return raw


def resolve_path_maybe_relative(path_raw: str | Path, repo_root: str | Path | None = None) -> Path:
    path = Path(path_raw)
    if not path.is_absolute() and repo_root is not None:
        path = Path(repo_root) / path
    return path


def idea_slug_from_bundle(
    bundle_dir: str | Path,
    repo_root: str | Path | None = None,
    default: str = "idea",
) -> str:
    meta = load_bundle_meta(bundle_dir)

    idea_slug_raw = str(meta.get("idea_slug", "")).strip()
    if idea_slug_raw:
        return slug_component(idea_slug_raw, default=default)

    idea_path_raw = str(meta.get("idea_path", "")).strip()
    if idea_path_raw:
        idea_path = resolve_path_maybe_relative(idea_path_raw, repo_root=repo_root)
        stem = (idea_path.stem or "").strip()
        if stem:
            return slug_component(stem, default=default)

    return slug_component(default, default="idea")


def bundle_id_from_bundle_dir(bundle_dir: str | Path) -> str:
    meta = load_bundle_meta(bundle_dir)
    bid = str(meta.get("bundle_id", "")).strip()
    if bid:
        return bid
    return Path(bundle_dir).name


def parent_run_dir_from_bundle_meta(bundle_dir: str | Path, repo_root: str | Path | None = None) -> Path | None:
    meta = load_bundle_meta(bundle_dir)
    raw = str(meta.get("parent_run_dir", "")).strip()
    if not raw:
        return None
    return resolve_path_maybe_relative(raw, repo_root=repo_root)


def support_paths_from_bundle_meta(bundle_dir: str | Path, repo_root: str | Path | None = None) -> list[Path]:
    meta = load_bundle_meta(bundle_dir)
    raw = meta.get("support_paths", [])
    if not isinstance(raw, list):
        return []

    out: list[Path] = []
    seen: set[str] = set()
    for item in raw:
        path_raw = str(item).strip()
        if not path_raw:
            continue
        path = resolve_path_maybe_relative(path_raw, repo_root=repo_root)
        path_resolved = path.resolve()
        key = str(path_resolved)
        if key in seen:
            continue
        seen.add(key)
        out.append(path_resolved)
    return out


def readonly_targets_from_bundle_meta(bundle_dir: str | Path, repo_root: str | Path | None = None) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()

    parent = parent_run_dir_from_bundle_meta(bundle_dir, repo_root=repo_root)
    if parent is not None:
        parent_resolved = parent.resolve()
        key = str(parent_resolved)
        if key not in seen:
            seen.add(key)
            out.append(parent_resolved)

    for support_path in support_paths_from_bundle_meta(bundle_dir, repo_root=repo_root):
        key = str(support_path)
        if key in seen:
            continue
        seen.add(key)
        out.append(support_path)
    return out


def validate_readonly_targets(paths: list[Path]) -> None:
    for path in paths:
        if not path.exists():
            raise FileNotFoundError(f"Read-only target does not exist: {path}")
        if not (path.is_file() or path.is_dir()):
            raise ValueError(f"Read-only target must be a file or directory: {path}")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def snapshot_file_tree(root: str | Path) -> dict[str, str]:
    base = Path(root)
    if not base.exists() or not base.is_dir():
        return {}
    out: dict[str, str] = {}
    for p in sorted(base.rglob("*")):
        if not p.is_file():
            continue
        try:
            rel = str(p.relative_to(base).as_posix())
            out[rel] = _sha256_file(p)
        except Exception:
            continue
    return out


def snapshot_readonly_targets(targets: list[str | Path]) -> dict[str, str]:
    """
    Snapshot mixed read-only targets (files and directories).

    Keys are stable and include type/existence sentinels so additions, deletions,
    and type changes are detectable via diff_file_snapshots.
    """
    out: dict[str, str] = {}
    normalized: list[Path] = []
    seen: set[str] = set()

    for target in targets:
        p = Path(target).resolve()
        key = str(p)
        if key in seen:
            continue
        seen.add(key)
        normalized.append(p)

    for base in sorted(normalized, key=lambda p: str(p)):
        base_key = str(base)
        sentinel_key = f"{base_key}::__target__"
        if not base.exists():
            out[sentinel_key] = "missing"
            continue
        if base.is_file():
            out[sentinel_key] = "file"
            out[f"{base_key}::__file__"] = _sha256_file(base)
            continue
        if base.is_dir():
            out[sentinel_key] = "dir"
            for child in sorted(base.rglob("*")):
                rel = child.relative_to(base).as_posix()
                child_key = f"{base_key}::{rel}"
                if child.is_dir():
                    out[child_key] = "dir"
                elif child.is_file():
                    out[child_key] = _sha256_file(child)
            continue
        out[sentinel_key] = "other"
    return out


def diff_file_snapshots(before: dict[str, str], after: dict[str, str]) -> list[str]:
    changed: list[str] = []
    keys = sorted(set(before) | set(after))
    for k in keys:
        if k not in before:
            changed.append(f"+ {k}")
            continue
        if k not in after:
            changed.append(f"- {k}")
            continue
        if before[k] != after[k]:
            changed.append(f"~ {k}")
    return changed


def now_id() -> str:
    import datetime
    return datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")

@dataclass
class Timer:
    t0: float = time.time()
    def sec(self) -> float:
        return time.time() - self.t0
