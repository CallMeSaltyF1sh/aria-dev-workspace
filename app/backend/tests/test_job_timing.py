import time
import uuid

import pytest
from sqlalchemy import insert

from devworkspace import services, vlm, vlm_batches
from devworkspace.storage import atomic_json, engine, jobs


@pytest.mark.parametrize("fail", [False, True])
def test_job_records_execution_time_on_success_and_failure(client, video, monkeypatch, fail):
    asset = client.post("/api/scan").json()["assets"][0]

    def run(*args, **kwargs):
        if fail:
            raise ValueError("Synthetic failure")
        return {"status": "completed"}

    monkeypatch.setattr(vlm, "run", run)
    job = services.submit_job(asset["id"], "vlm", {})
    for _ in range(100):
        value = client.get("/api/jobs/" + job["id"]).json()
        if value["status"] in {"completed", "failed"}:
            break
        time.sleep(0.01)
    assert value["status"] == ("failed" if fail else "completed")
    assert value["started_at"] and value["finished_at"]
    assert value["seconds"] >= 0


@pytest.mark.parametrize("legacy", [False, True])
def test_batch_duration_is_wall_time_and_historical_unknown(client, legacy):
    batch_id = str(uuid.uuid4())
    children = []
    with engine.begin() as connection:
        for index, end in enumerate(["10", "30"]):
            job_id = str(uuid.uuid4())
            connection.execute(
                insert(jobs).values(
                    id=job_id,
                    asset_id=str(index),
                    kind="vlm",
                    key=job_id,
                    status="completed",
                    created_at="2026-01-01T00:00:00+00:00",
                    finished_at=f"2026-01-01T00:00:{end}+00:00" if not legacy else None,
                    seconds=10 if not legacy else None,
                )
            )
            children.append(
                {
                    "asset_id": str(index),
                    "video_id": f"{index}.mp4",
                    "garment": "G1",
                    "job_id": job_id,
                    "error": None,
                }
            )
    manifest = {
        "id": batch_id,
        "name": "Timing",
        "created_at": "2026-01-01T00:00:00+00:00",
        "settings": {},
        "provider": "aihubmix",
        "model": "test",
        "children": children,
    }
    if not legacy:
        manifest["timing_version"] = 1
    atomic_json(vlm_batches.path(batch_id), manifest)
    value = client.get("/api/vlm/batches/" + batch_id).json()
    assert value["seconds"] == (None if legacy else 30)
    assert bool(value["finished_at"]) is not legacy
    assert client.get("/api/vlm/batches").json()[0]["seconds"] == value["seconds"]


def test_legacy_run_without_duration_has_nullable_summary():
    value = {
        "id": "old",
        "created_at": "2026-01-01T00:00:00Z",
        "settings": {},
        "counts": {"valid": 1, "invalid_output": 0, "request_failed": 0},
    }
    assert vlm.summary(value)["seconds"] is None
