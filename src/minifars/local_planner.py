from __future__ import annotations
from pathlib import Path
from typing import Dict, Any
from .utils import load_yaml, save_yaml

def autogen_plan(template_path: Path, out_path: Path, idea_text: str) -> Dict[str, Any]:
    plan = load_yaml(template_path)
    first = (idea_text.strip().splitlines()[0] if idea_text.strip() else "idea").strip()
    if len(first) > 60:
        first = first[:60].rstrip() + "..."
    plan["run"]["name"] = "bundle_" + "_".join(first.split()).replace("/", "_")
    # Keep walltime strict as requested
    plan["run"]["walltime_minutes"] = 2
    save_yaml(plan, out_path)
    return plan
