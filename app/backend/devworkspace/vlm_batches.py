"""Persistent batch manifests referencing the existing, bounded processing queue."""

import uuid
from datetime import datetime

from sqlalchemy import select

from . import prompts, services, vlm
from .storage import LOCK, WORK, asset_row, atomic_json, engine, jobs, read_json

FOLDER = WORK / "vlm_batches"
TERMINAL = {"completed", "partially_completed", "failed", "interrupted", "cancelled"}


def path(batch_id):
    try:
        if str(uuid.UUID(batch_id)) != batch_id:
            raise ValueError
    except ValueError:
        raise FileNotFoundError("Batch task not found.") from None
    return FOLDER / f"{batch_id}.json"


def create(name, items, settings):
    route = vlm.require_route(settings["model"])
    if len({item["asset_id"] for item in items}) != len(items):
        raise ValueError("Select each recording only once.")
    settings = {
        **settings,
        "prompt_id": prompts.get(settings["prompt_id"] or prompts.latest())["id"],
    }
    with LOCK:
        children = []
        for item in items:
            asset = asset_row(item["asset_id"])
            services.require_current_source(asset)
            if not asset["path"].lower().endswith(".mp4") or asset["info"]["status"] == "error":
                raise ValueError(f"{asset['path']}: prepare a playable MP4 first.")
            children.append(
                {
                    "asset_id": asset["id"],
                    "video_id": asset["path"],
                    "garment": item["garment"],
                    "job_id": None,
                    "error": None,
                }
            )
        batch_id = str(uuid.uuid4())
        value = {
            "id": batch_id,
            "name": name.strip() or "Batch VLM run",
            "created_at": services.now(),
            "timing_version": 1,
            "settings": settings,
            "provider": route["provider"],
            "model": route["model"],
            "children": children,
        }
        atomic_json(path(batch_id), value)
        for child in children:
            try:
                job = services.submit_job(
                    child["asset_id"],
                    "vlm",
                    {
                        **settings,
                        "garment": child["garment"],
                        "batch_id": batch_id,
                    },
                )
                child["job_id"] = job["id"]
            except Exception as error:
                child["error"] = str(error)
                child["finished_at"] = services.now()
            atomic_json(path(batch_id), value)
    return get(batch_id)


def get(batch_id):
    with LOCK:
        filename = path(batch_id)
        if not filename.exists():
            raise FileNotFoundError("Batch task not found.")
        value = read_json(filename)
    with engine.connect() as connection:
        job_ids = [child["job_id"] for child in value["children"] if child["job_id"]]
        records = {
            row["id"]: dict(row)
            for row in connection.execute(select(jobs).where(jobs.c.id.in_(job_ids))).mappings()
        }
    for child in value["children"]:
        job = records.get(child["job_id"])
        result = (job or {}).get("result") or {}
        run_id = result.get("id")
        if run_id and not (WORK / "vlm" / child["asset_id"] / f"{run_id}.json").exists():
            run_id = None
        elapsed = (job or {}).get("seconds")
        if elapsed is None and (job or {}).get("status") == "running" and job.get("started_at"):
            elapsed = max(
                0,
                round(
                    (
                        datetime.fromisoformat(services.now())
                        - datetime.fromisoformat(job["started_at"])
                    ).total_seconds(),
                    1,
                ),
            )
        child.update(
            {
                "status": result.get("status")
                or (job or {}).get("status")
                or ("failed" if child["error"] else "interrupted"),
                "error": (job or {}).get("error") or result.get("error") or child["error"],
                "progress": (job or {}).get("progress"),
                "run_id": run_id,
                "counts": result.get("counts"),
                "seconds": elapsed if elapsed is not None else result.get("seconds"),
                "finished_at": (job or {}).get("finished_at") or child.get("finished_at"),
            }
        )
        if not job and not child["error"]:
            child["error"] = "Processing job unavailable. Create a new batch to retry."
    states = [child["status"] for child in value["children"]]
    completed = sum(state in TERMINAL for state in states)
    if "running" in states:
        status = "running"
    elif "queued" in states:
        status = "running" if completed else "queued"
    elif all(state == "completed" for state in states):
        status = "completed"
    elif "interrupted" in states:
        status = "interrupted"
    elif all(state == "failed" for state in states):
        status = "failed"
    else:
        status = "partially_completed"
    finished_at = value.get("finished_at")
    seconds = value.get("seconds")
    if value.get("timing_version") == 1:
        if completed == len(states):
            ends = [child.get("finished_at") for child in value["children"]]
            if all(ends):
                finished_at = max(ends)
        end = finished_at or (services.now() if status in {"queued", "running"} else None)
        if end:
            seconds = max(
                0,
                round(
                    (
                        datetime.fromisoformat(end) - datetime.fromisoformat(value["created_at"])
                    ).total_seconds(),
                    1,
                ),
            )
    if finished_at and not value.get("finished_at"):
        with LOCK:
            saved = read_json(filename)
            atomic_json(filename, {**saved, "finished_at": finished_at, "seconds": seconds})
    return {
        **value,
        "status": status,
        "completed": completed,
        "total": len(states),
        "seconds": seconds,
        "finished_at": finished_at,
    }


def delete(batch_id):
    current = get(batch_id)
    if current["status"] not in TERMINAL:
        raise RuntimeError("Wait for the batch task to finish before deleting it.")
    with LOCK:
        filename = path(batch_id)
        if not filename.exists():
            raise FileNotFoundError("Batch task not found.")
        filename.unlink()


def listing(asset_id=None):
    values = [get(file.stem) for file in FOLDER.glob("*.json")]
    if asset_id:
        values = [
            value for value in values if any(c["asset_id"] == asset_id for c in value["children"])
        ]
    return sorted(values, key=lambda value: value["created_at"], reverse=True)
