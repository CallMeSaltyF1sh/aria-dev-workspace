import hashlib
import json
import os
import shutil
import threading
import uuid
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, insert, select, update

from . import media, frame_sets, vlm, study_metadata
from .storage import (
    DATA,
    LOCK,
    WORK,
    asset_row,
    assets,
    atomic_json,
    digest,
    draft_path,
    engine,
    is_in_mounted_folders,
    jobs,
    list_folders,
    read_json,
    resolve_folder_for_path,
    source_path,
)

POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="media")
CANCEL_EVENTS: dict[str, threading.Event] = {}
LABELS_VERSION = "dressing-v2"
PHASES = {
    "P0": {"name": "No Task Action", "color": "#e4e4e7"},
    "P1": {"name": "Locate Mannequin", "color": "#d9f0a3"},
    "P2": {"name": "Acquire Garment", "color": "#f9e5ac"},
    "P3": {"name": "Orient Garment", "color": "#fbd4bc"},
    "P4": {"name": "Position Garment", "color": "#c7ddff"},
    "P5": {"name": "Adjust Garment", "color": "#c5eadc"},
    "P6": {"name": "Fasten Garment", "color": "#fbcfe8"},
    "unclear": {"name": "Action cannot be identified", "color": "#e6d8f7"},
}


def now():
    return datetime.now(UTC).isoformat()


def require_current_source(asset):
    path = source_path(asset["path"], exists=True)
    stat = path.stat()
    if f"{stat.st_size}:{stat.st_mtime_ns}" != asset["fingerprint"]:
        raise ValueError("Source changed on disk. Scan data/ before continuing.")
    return path


def vlm_runs_count(asset_id):
    return sum(1 for _ in (WORK / "vlm" / asset_id).glob("*.json"))


def has_saved_work(asset_id):
    return draft_path(asset_id).exists() or vlm_runs_count(asset_id) > 0


def purge_asset(connection, asset_id):
    connection.execute(delete(jobs).where(jobs.c.asset_id == asset_id))
    connection.execute(delete(assets).where(assets.c.id == asset_id))
    for folder in ("annotations", "frames", "vlm", "previews"):
        shutil.rmtree(WORK / folder / asset_id, ignore_errors=True)


def _stored_path(resolved: Path) -> str:
    if resolved.is_relative_to(DATA):
        return resolved.relative_to(DATA).as_posix()
    return str(resolved)


def _is_live_in_folders(stored: str, folders: list[dict]) -> bool:
    try:
        path = source_path(stored)
    except ValueError:
        return False
    return is_in_mounted_folders(path, folders) and path.exists()


def scan():
    with LOCK, engine.begin() as connection:
        folders = list_folders()
        previous = [dict(row) for row in connection.execute(select(assets)).mappings()]
        active_ids = {
            row[0]
            for row in connection.execute(
                select(jobs.c.asset_id).where(jobs.c.status.in_(["queued", "running"]))
            )
        }
        paths = {row["path"]: row for row in previous}
        seen = set()
        seen_realpaths: set[str] = set()
        for folder in folders:
            root = Path(folder["path"])
            if not root.is_dir():
                continue
            root_resolved = root.resolve()
            for directory, subdirs, filenames in os.walk(root_resolved, followlinks=False):
                subdirs[:] = [
                    name
                    for name in subdirs
                    if not name.startswith(".")
                    and not os.path.join(directory, name).endswith(".pending")
                    and not Path(directory, name).is_symlink()
                ]
                for name in filenames:
                    if name.startswith("."):
                        continue
                    candidate = Path(directory, name)
                    if candidate.is_symlink():
                        continue
                    if candidate.suffix.lower() != ".mp4":
                        continue
                    resolved = candidate.resolve()
                    if not resolved.is_relative_to(root_resolved):
                        continue
                    real_key = str(resolved)
                    if real_key in seen_realpaths:
                        continue
                    seen_realpaths.add(real_key)
                    stored = _stored_path(resolved)
                    stat = resolved.stat()
                    fingerprint = f"{stat.st_size}:{stat.st_mtime_ns}"
                    device = f"{stat.st_dev}:{stat.st_ino}"
                    row = paths.get(stored)
                    if row is None:
                        row = next(
                            (
                                old
                                for old in previous
                                if old["device"] == device
                                and old["id"] not in seen
                                and not _is_live_in_folders(old["path"], folders)
                            ),
                            None,
                        )
                    if row and row["fingerprint"] == fingerprint and not row["missing"]:
                        seen.add(row["id"])
                        inferred = study_metadata.fill_missing(stored, row["study"])
                        if row["path"] != stored or inferred != row["study"]:
                            connection.execute(
                                update(assets)
                                .where(assets.c.id == row["id"])
                                .values(path=stored, study=inferred)
                            )
                        continue
                    try:
                        info = media.probe(resolved)
                        file_hash = digest(resolved)
                    except Exception as error:
                        info = {"status": "error", "error": str(error)}
                        file_hash = digest(resolved)
                    if row is None:
                        row = next(
                            (
                                old
                                for old in previous
                                if old["hash"] == file_hash
                                and old["id"] not in seen
                                and not _is_live_in_folders(old["path"], folders)
                            ),
                            None,
                        )
                    asset_id = row["id"] if row else str(uuid.uuid4())
                    seen.add(asset_id)
                    values = dict(
                        path=stored,
                        fingerprint=fingerprint,
                        hash=file_hash,
                        device=device,
                        info=info,
                        missing=0,
                        study=study_metadata.fill_missing(stored, row["study"] if row else {}),
                    )
                    if row:
                        connection.execute(
                            update(assets).where(assets.c.id == asset_id).values(**values)
                        )
                    else:
                        connection.execute(insert(assets).values(id=asset_id, **values))
        for old in previous:
            if old["id"] not in seen:
                if old["id"] in active_ids or has_saved_work(old["id"]):
                    connection.execute(
                        update(assets).where(assets.c.id == old["id"]).values(missing=1)
                    )
                else:
                    purge_asset(connection, old["id"])
    return list_assets()


def list_assets():
    folders = list_folders()
    with engine.connect() as connection:
        result = [dict(row) for row in connection.execute(select(assets)).mappings()]
    for row in result:
        row["annotation"] = "not_started"
        if draft_path(row["id"]).exists():
            draft = read_json(draft_path(row["id"]))
            row["annotation"] = "source_changed" if draft["source_hash"] != row["hash"] else "saved"
        if row["missing"]:
            row["info"] = {**row["info"], "status": "missing"}
        try:
            resolved = source_path(row["path"])
            folder = resolve_folder_for_path(resolved, folders)
        except ValueError:
            resolved = None
            folder = None
        row["folder_id"] = folder["id"] if folder else None
        if folder and resolved is not None:
            row["display_path"] = resolved.relative_to(Path(folder["path"]).resolve()).as_posix()
        else:
            row["display_path"] = Path(row["path"]).name
    return sorted(result, key=lambda row: row["path"])


def list_directories():
    directories = []
    for directory, folders, _ in os.walk(DATA, followlinks=False):
        folders[:] = [
            name
            for name in folders
            if not (os.path.join(directory, name)).endswith(".pending")
            and not (DATA / os.path.relpath(os.path.join(directory, name), DATA)).is_symlink()
        ]
        directories.append(
            os.path.relpath(directory, DATA).replace(".", "", 1)
            if directory == str(DATA)
            else os.path.relpath(directory, DATA)
        )
    return sorted(directories)


def ensure_idle(asset_ids):
    with engine.connect() as connection:
        active = connection.execute(
            select(jobs).where(
                jobs.c.asset_id.in_(asset_ids),
                jobs.c.status.in_(["queued", "running"]),
            )
        ).first()
        if active:
            raise ValueError("Media processing is active. Wait for it to finish before deleting.")


def deletion_preview(ids=None, directory=None):
    if directory is not None:
        path = source_path(directory, exists=True)
        if path == DATA or not path.is_dir():
            raise ValueError("Choose a child folder.")
        paths = [item for item in path.rglob("*") if item.is_file() or item.is_symlink()]
        if any(item.is_symlink() for item in path.rglob("*")):
            raise ValueError("Remove symbolic links before deleting this folder.")
        rows = [row for row in list_assets() if source_path(row["path"]).is_relative_to(path)]
        missing_rows = [row for row in rows if not source_path(row["path"]).exists()]
    else:
        rows = [asset_row(asset_id) for asset_id in dict.fromkeys(ids or [])]
        if not rows:
            raise ValueError("Select at least one recording.")
        live_rows = [row for row in rows if source_path(row["path"]).exists()]
        missing_rows = [row for row in rows if not source_path(row["path"]).exists()]
        paths = [source_path(row["path"], exists=True) for row in live_rows]
    ensure_idle([row["id"] for row in rows])
    files = sorted({_stored_path(item) for item in paths})
    records = sorted(row["path"] for row in missing_rows)
    stamps = [
        ("file", _stored_path(item), item.stat().st_size, item.stat().st_mtime_ns)
        for item in paths
    ] + [("missing", row["id"], row["path"]) for row in missing_rows]
    token = hashlib.sha256(json.dumps(sorted(stamps)).encode()).hexdigest()
    return {
        "files": files,
        "records": records,
        "token": token,
        "annotations": sum(draft_path(row["id"]).exists() for row in rows),
        "frame_groups": sum(len(frame_groups(row["id"])) for row in rows),
        "vlm_runs": sum(vlm_runs_count(row["id"]) for row in rows),
    }


def delete_files(ids, directory, token):
    with LOCK:
        preview = deletion_preview(ids, directory)
        if preview["token"] != token:
            raise ValueError("Files changed since confirmation. Review the deletion again.")
        if directory is not None:
            target_dir = source_path(directory, exists=True)
            missing_ids = [
                row["id"]
                for row in list_assets()
                if source_path(row["path"]).is_relative_to(target_dir)
                and not source_path(row["path"]).exists()
            ]
            shutil.rmtree(target_dir)
        else:
            missing_ids = [
                asset_id
                for asset_id in dict.fromkeys(ids or [])
                if not source_path(asset_row(asset_id)["path"]).exists()
            ]
            for relative in preview["files"]:
                source_path(relative, exists=True).unlink()
        if missing_ids:
            with engine.begin() as connection:
                for asset_id in missing_ids:
                    purge_asset(connection, asset_id)
        return scan()


def get_draft(asset_id):
    asset = asset_row(asset_id)
    duration = round(asset["info"].get("duration_ms", 0))
    if draft_path(asset_id).exists():
        draft = read_json(draft_path(asset_id))
        return {**draft, "source_changed": draft["source_hash"] != asset["hash"]}
    return {
        "asset_id": asset_id,
        "source_hash": asset["hash"],
        "duration_ms": duration,
        "revision": 0,
        "schema_version": 1,
        "labels_version": LABELS_VERSION,
        "time_basis": asset["info"].get("time_basis", "media_time"),
        "intervals": [{"start_ms": 0, "end_ms": duration, "phase": None}],
        "source_changed": False,
    }


def check_intervals(intervals, duration):
    end = 0
    for index, interval in enumerate(intervals):
        start, stop, phase = interval["start_ms"], interval["end_ms"], interval["phase"]
        if start != end or stop <= start or stop > duration or phase not in [None, *PHASES]:
            raise ValueError("Intervals must cover the recording without gaps or overlaps.")
        if index < len(intervals) - 1 and stop % 100:
            raise ValueError("Editable boundaries must use 0.1-second steps.")
        if index < len(intervals) - 1 and stop - start < 100:
            raise ValueError("Segments must be at least 0.1 seconds.")
        end = stop
    if not intervals or end != duration:
        raise ValueError("Annotation must cover the complete recording.")


def save_draft(asset_id, revision, intervals):
    with LOCK:
        asset = asset_row(asset_id)
        require_current_source(asset)
        draft = get_draft(asset_id)
        if draft["source_changed"]:
            raise ValueError(
                "Source changed. Review the new recording before replacing its annotation."
            )
        if draft["revision"] != revision:
            raise RuntimeError("A newer draft was saved. Reload before editing again.")
        check_intervals(intervals, round(asset["info"].get("duration_ms", 0)))
        draft.update(
            intervals=intervals,
            revision=revision + 1,
            saved_at=now(),
            annotator_id="local",
            source_changed=False,
        )
        atomic_json(draft_path(asset_id), draft)
        return draft


def frame_groups(asset_id):
    directory = WORK / "frames" / asset_id
    result = []
    current = asset_row(asset_id)
    for path in directory.glob("*/manifest.json"):
        if path.parent.name.endswith(".pending"):
            continue
        try:
            stat = path.stat()
            cached, _ = frame_sets.cached_manifest(path, stat.st_mtime_ns, stat.st_size)
            value = dict(cached)
            value["source_changed"] = value["source_hash"] != current["hash"]
            result.append(value)
        except (ValueError, OSError):
            continue
    return sorted(result, key=lambda value: value["created_at"], reverse=True)


def create_frames(asset, settings, progress=lambda *_: None):
    return frame_sets.generate(asset, settings, progress)


def submit_job(asset_id, kind, settings=None):
    with LOCK, engine.begin() as connection:
        asset = asset_row(asset_id)
        require_current_source(asset)
        if asset["info"]["status"] == "error":
            raise ValueError(asset["info"].get("error", "Media cannot be decoded."))
        key = json.dumps([kind, asset["hash"], settings], sort_keys=True)
        active = (
            connection.execute(
                select(jobs).where(
                    jobs.c.asset_id == asset_id,
                    jobs.c.key == key,
                    jobs.c.status.in_(["queued", "running"]),
                )
            )
            .mappings()
            .first()
        )
        if active:
            return dict(active)
        job = {
            "id": str(uuid.uuid4()),
            "asset_id": asset_id,
            "kind": kind,
            "key": key,
            "status": "queued",
            "created_at": now(),
        }
        connection.execute(insert(jobs).values(**job))
        cancel_event = threading.Event()
        CANCEL_EVENTS[job["id"]] = cancel_event

    def work():
        started = None
        try:
            if cancel_event.is_set():
                return
            with LOCK, engine.begin() as connection:
                if cancel_event.is_set():
                    return
                connection.execute(
                    update(jobs)
                    .where(jobs.c.id == job["id"])
                    .values(status="running", started_at=now())
                )
            started = time.monotonic()
            if kind in {"frames", "vlm"}:
                last_update = 0.0
                last_stage = None
                events = []
                progress_lock = threading.Lock()

                def progress(completed, total, stage, event=None):
                    nonlocal last_update, last_stage
                    if cancel_event.is_set():
                        return
                    with progress_lock:
                        if event is not None:
                            events.append(event)
                            if len(events) > 80:
                                del events[:-80]
                        clock = time.monotonic()
                        if (
                            event is not None
                            or stage != last_stage
                            or clock - last_update >= 0.25
                            or completed == total
                        ):
                            payload = {
                                "completed": completed,
                                "total": total,
                                "stage": stage,
                            }
                            if events:
                                payload["events"] = list(events)
                            with engine.begin() as connection:
                                connection.execute(
                                    update(jobs)
                                    .where(jobs.c.id == job["id"])
                                    .values(progress=payload)
                                )
                            last_update, last_stage = clock, stage

                if kind == "vlm":
                    result = vlm.run(asset, settings, progress, cancel_event=cancel_event)
                else:
                    result = frame_sets.summary(
                        create_frames(asset, settings, progress), asset["hash"]
                    )
            else:
                output = media.make_proxy(source_path(asset["path"], exists=True), asset)
                result = {"path": output.relative_to(WORK).as_posix()}
            with LOCK, engine.begin() as connection:
                if cancel_event.is_set():
                    return
                failed_run = kind == "vlm" and result.get("status") == "failed"
                connection.execute(
                    update(jobs)
                    .where(jobs.c.id == job["id"])
                    .values(
                        status="failed" if failed_run else "completed",
                        result=result,
                        error=result.get("error") if failed_run else None,
                        finished_at=now(),
                        seconds=round(time.monotonic() - started, 1),
                    )
                )
        except vlm.CancelledError:
            with LOCK, engine.begin() as connection:
                connection.execute(
                    update(jobs)
                    .where(jobs.c.id == job["id"])
                    .values(status="cancelled", error="Cancelled by user.")
                )
        except Exception as error:
            with LOCK, engine.begin() as connection:
                if cancel_event.is_set():
                    return
                connection.execute(
                    update(jobs)
                    .where(jobs.c.id == job["id"])
                    .values(
                        status="failed",
                        error=str(error),
                        finished_at=now(),
                        seconds=round(time.monotonic() - started, 1)
                        if started is not None
                        else None,
                    )
                )
        finally:
            with LOCK, engine.begin() as connection:
                connection.execute(
                    update(jobs)
                    .where(jobs.c.id == job["id"], jobs.c.finished_at.is_(None))
                    .values(
                        finished_at=now(),
                        seconds=round(time.monotonic() - started, 1)
                        if started is not None
                        else None,
                    )
                )
                CANCEL_EVENTS.pop(job["id"], None)

    POOL.submit(work)
    return job


def cancel_job(job_id):
    with LOCK, engine.begin() as connection:
        row = connection.execute(select(jobs).where(jobs.c.id == job_id)).mappings().first()
        if row is None:
            raise FileNotFoundError("Processing job not found.")
        if row["status"] in {"queued", "running"}:
            event = CANCEL_EVENTS.get(job_id)
            if event is not None:
                event.set()
            connection.execute(
                update(jobs)
                .where(jobs.c.id == job_id)
                .values(
                    status="cancelled",
                    error="Cancelled by user.",
                    finished_at=now(),
                    seconds=max(
                        0,
                        round(
                            (
                                datetime.now(UTC) - datetime.fromisoformat(row["started_at"])
                            ).total_seconds(),
                            1,
                        ),
                    )
                    if row["started_at"]
                    else None,
                )
            )
            row = connection.execute(select(jobs).where(jobs.c.id == job_id)).mappings().first()
        return dict(row)


def ensure_study_metadata(asset_id):
    with LOCK, engine.begin() as connection:
        row = connection.execute(select(assets).where(assets.c.id == asset_id)).mappings().first()
        if row is None:
            raise FileNotFoundError("Recording not found.")
        inferred = study_metadata.fill_missing(row["path"], row["study"])
        if inferred != row["study"]:
            connection.execute(update(assets).where(assets.c.id == asset_id).values(study=inferred))
    return asset_row(asset_id)
