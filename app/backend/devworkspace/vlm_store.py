"""Persistence and query helpers for saved VLM runs."""

import os
import re
import time
import uuid
from datetime import UTC, datetime

from dotenv import load_dotenv

from . import prompts
from .storage import LOCK, ROOT, WORK, atomic_json, read_json

# .env.local wins over the shell, so the project endpoint is used even if one is exported.
load_dotenv(ROOT / ".env.local", override=True)
API_URL = os.environ.get("VLM_API_URL", "https://aihubmix.com/v1/chat/completions")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
GATEWAY_URL = "https://ai-gateway.vercel.sh/v1/chat/completions"


def merge(windows):
    segments = []
    for window in windows:
        if segments and segments[-1]["label"] == window["label"]:
            segments[-1]["end_ms"] = window["end_ms"]
        else:
            segments.append(
                {
                    "label": window["label"],
                    "start_ms": window["start_ms"],
                    "end_ms": window["end_ms"],
                }
            )
    return segments


def outcome(counts):
    if not counts.get("valid", 0):
        return "failed"
    if counts.get("invalid_output", 0) or counts.get("request_failed", 0):
        return "partially_completed"
    return "completed"


def saved_provider(api_url):
    """Provider of a run saved before runs recorded it, from the endpoint it called."""
    if api_url == GATEWAY_URL:
        return "vercel"
    if api_url == OPENROUTER_URL:
        return "openrouter"
    if not api_url or api_url == API_URL or "aihubmix.com" in api_url:
        return "aihubmix"
    return "self_hosted"


def summary(value):
    return {key: value[key] for key in ("id", "created_at", "settings", "counts")} | {
        "seconds": value.get("seconds"),
        "mode": value.get("mode", value.get("settings", {}).get("mode", "slide")),
        "status": value.get("status", outcome(value["counts"])),
        "error": value.get("error"),
        "provider": value.get("provider") or saved_provider(value.get("api_url", "")),
    }


def save_run(
    asset, group, mode, settings, garment, prompt, started, counts, status, error, windows, *, route
):
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    result = {
        "id": run_id,
        "asset_id": asset["id"],
        "source_hash": asset["hash"],
        "frame_set_id": group["id"],
        "created_at": datetime.now(UTC).isoformat(),
        "mode": mode,
        "api_url": route["api_url"],
        "provider": route["provider"],
        "settings": {
            **settings,
            "model": route["model"],
            "provider": route["provider"],
            "garment": garment,
        },
        "prompt_id": prompt["id"],
        "prompt_hash": prompt["hash"],
        # The wording itself, so the run stays readable even if prompts/ changes.
        "prompt": {key: prompt[key] for key in ("name", *prompts.EDITABLE)},
        "seconds": round(time.time() - started, 1),
        "counts": counts,
        "status": status,
        "error": error,
        "windows": windows,
        "phases": merge(windows),
    }
    atomic_json(WORK / "vlm" / asset["id"] / f"{run_id}.json", result)
    return summary(result)


def runs(asset_id):
    folder = WORK / "vlm" / asset_id
    values = [summary(read_json(path)) for path in folder.glob("*.json")]
    return sorted(values, key=lambda value: value["created_at"], reverse=True)


def all_runs(assets):
    """Every saved run across recordings, newest first."""
    values = []
    for asset in assets:
        for path in (WORK / "vlm" / asset["id"]).glob("*.json"):
            run = read_json(path)
            values.append(
                summary(run)
                | {
                    "asset_id": asset["id"],
                    "video_id": asset["path"],
                    # Runs saved before prompt versions all used v1's wording.
                    "prompt_id": run.get("prompt_id", "v1"),
                    "prompt_hash": run["prompt_hash"],
                }
            )
    return sorted(values, key=lambda value: value["created_at"], reverse=True)


def run_path(asset_id, run_id):
    if not re.fullmatch(r"[0-9TZ]{16}-[a-f0-9]{6}", run_id):
        raise FileNotFoundError("VLM run not found.")
    try:
        if str(uuid.UUID(asset_id)) != asset_id:
            raise ValueError
    except ValueError:
        raise FileNotFoundError("VLM run not found.") from None
    return WORK / "vlm" / asset_id / f"{run_id}.json"


def get(asset_id, run_id):
    path = run_path(asset_id, run_id)
    if not path.exists():
        raise FileNotFoundError("VLM run not found.")
    value = read_json(path)
    return value | summary(value)


def delete(asset_id, run_id):
    with LOCK:
        path = run_path(asset_id, run_id)
        if not path.exists():
            raise FileNotFoundError("VLM run not found.")
        path.unlink()


def delete_runs(refs):
    """Delete one or more saved runs specified as '<asset_id>/<run_id>'."""
    targets = []
    seen = set()
    for ref in refs:
        parts = ref.split("/")
        if len(parts) != 2:
            raise ValueError(f"Invalid run reference: {ref}")
        key = (parts[0], parts[1])
        if key in seen:
            continue
        seen.add(key)
        targets.append(run_path(*key))
    with LOCK:
        missing = [p for p in targets if not p.exists()]
        if missing:
            raise FileNotFoundError("VLM run not found.")
        for path in targets:
            path.unlink()
    return len(targets)
