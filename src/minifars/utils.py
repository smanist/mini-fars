from __future__ import annotations
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict
import yaml

_SLUG_PART_RE = re.compile(r"[^A-Za-z0-9]+")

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
        idea_path = Path(idea_path_raw)
        if not idea_path.is_absolute() and repo_root is not None:
            idea_path = Path(repo_root) / idea_path
        stem = (idea_path.stem or "").strip()
        if stem:
            return slug_component(stem, default=default)

    return slug_component(default, default="idea")


def now_id() -> str:
    import datetime
    return datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")

@dataclass
class Timer:
    t0: float = time.time()
    def sec(self) -> float:
        return time.time() - self.t0
