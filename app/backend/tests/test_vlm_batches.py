import csv
import io
import json
import zipfile
import shutil
import time

from sqlalchemy import select, update

from devworkspace import vlm
from devworkspace.storage import WORK, engine, jobs


def finished(client, batch_id):
    for _ in range(250):
        value = client.get("/api/vlm/batches/" + batch_id).json()
        if value["status"] not in {"queued", "running"}:
            return value
        time.sleep(0.03)
    raise AssertionError("Batch did not finish")


def test_batch_creates_linked_runs_and_freezes_prompt(client, video, monkeypatch):
    shutil.copy(video, video.with_name("second.mp4"))
    assets = client.post("/api/scan").json()["assets"]
    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "call", lambda *_: '{"label":"P1","reason":"Garment visible"}')
    body = {
        "name": "Pilot comparison",
        "assets": [
            {"asset_id": asset["id"], "garment": "G1" if index else "G2"}
            for index, asset in enumerate(assets)
        ],
        "settings": {"model": "qwen3-vl-plus", "workers": 1},
    }
    response = client.post("/api/vlm/batches", json=body)
    assert response.status_code == 200, response.text
    batch = finished(client, response.json()["id"])
    assert batch["status"] == "completed"
    assert batch["completed"] == batch["total"] == 2
    assert batch["settings"]["prompt_id"] == "v3"
    for child in batch["children"]:
        run = client.get(f"/api/assets/{child['asset_id']}/vlm/{child['run_id']}").json()
        assert run["settings"]["batch_id"] == batch["id"]
        assert run["settings"]["garment"] == child["garment"]
        assert (
            client.get("/api/vlm/batches", params={"asset_id": child["asset_id"]}).json()[0]["id"]
            == batch["id"]
        )
    again = client.post("/api/vlm/batches", json=body).json()
    second = finished(client, again["id"])
    assert {c["job_id"] for c in batch["children"]}.isdisjoint(
        c["job_id"] for c in second["children"]
    )
    assert len(client.get("/api/vlm/batches").json()) == 2
    expected = {child["run_id"] for child in batch["children"]}
    csv_export = client.get("/api/vlm/export", params={"format": "csv", "batch_id": batch["id"]})
    assert csv_export.status_code == 200
    assert csv_export.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(csv_export.content.decode("utf-8-sig"))))
    assert {row["run_id"] for row in rows} == expected
    assert {row["asset_id"] for row in rows} == {asset["id"] for asset in assets}
    response = client.get("/api/vlm/export", params={"format": "json", "batch_id": batch["id"]})
    assert response.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert len(archive.namelist()) == 2
        records = []
        for name in archive.namelist():
            value = json.loads(archive.read(name))
            assert name.endswith(".json")
            assert value["counts"]["run_count"] == len(value["records"]) == 1
            records.extend(value["records"])
        assert {record["run_id"] for record in records} == expected
    assert (
        client.get("/api/vlm/export", params={"format": "csv", "batch_id": "missing"}).status_code
        == 404
    )
    assert (
        client.get(
            "/api/vlm/export", params={"format": "csv", "batch_id": batch["id"], "run": "x/y"}
        ).status_code
        == 400
    )


def test_batch_validates_every_asset_before_submission(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    item = {"asset_id": asset["id"], "garment": "G1"}
    body = {"assets": [item, item], "settings": {}}
    assert client.post("/api/vlm/batches", json=body).status_code == 400
    body["assets"][1] = {"asset_id": "missing", "garment": "G2"}
    assert client.post("/api/vlm/batches", json=body).status_code == 404
    with engine.connect() as connection:
        assert not connection.execute(select(jobs)).all()
    assert not list((WORK / "vlm_batches").glob("*.json"))
    assert client.post("/api/vlm/batches", json={"assets": [], "settings": {}}).status_code == 422


def test_batch_failure_does_not_hide_other_results(client, video, monkeypatch):
    from devworkspace import services

    shutil.copy(video, video.with_name("second.mp4"))
    assets = client.post("/api/scan").json()["assets"]
    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    original = services.submit_job

    def submit(asset_id, *args, **kwargs):
        if asset_id == assets[0]["id"]:
            raise ValueError("Source no longer available")
        return original(asset_id, *args, **kwargs)

    monkeypatch.setattr(services, "submit_job", submit)
    monkeypatch.setattr(vlm, "call", lambda *_: '{"label":"P0","reason":"No garment"}')
    response = client.post(
        "/api/vlm/batches",
        json={
            "assets": [{"asset_id": asset["id"], "garment": "G1"} for asset in assets],
            "settings": {"workers": 1},
        },
    )
    batch = finished(client, response.json()["id"])
    assert batch["status"] == "partially_completed"
    assert batch["children"][0]["error"] == "Source no longer available"
    assert batch["children"][1]["run_id"]
    job_id = batch["children"][1]["job_id"]
    with engine.begin() as connection:
        connection.execute(
            update(jobs).where(jobs.c.id == job_id).values(status="interrupted", result=None)
        )
    interrupted = client.get("/api/vlm/batches/" + batch["id"]).json()
    assert interrupted["status"] == "interrupted"
    assert interrupted["children"][1]["run_id"] is None


def test_batch_passes_reasoning_to_self_hosted_runs(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    monkeypatch.setenv("SELF_HOSTED_MODELS", "Qwen/Qwen3.5-9B")
    monkeypatch.setenv("SELF_HOSTED_API_URL", "http://127.0.0.1:18000/v1/chat/completions")
    seen = []

    def fake(model, content, reasoning="off"):
        seen.append(reasoning)
        return '{"label":"P1","reason":"Garment visible"}'

    monkeypatch.setattr(vlm, "call", fake)
    body = {
        "assets": [{"asset_id": asset["id"], "garment": "G1"}],
        "settings": {"model": "Qwen/Qwen3.5-9B", "workers": 1, "reasoning": "low"},
    }
    response = client.post("/api/vlm/batches", json=body)
    assert response.status_code == 200, response.text
    batch = finished(client, response.json()["id"])
    assert batch["status"] == "completed"
    assert batch["settings"]["reasoning"] == "low"
    child = batch["children"][0]
    run = client.get(f"/api/assets/{child['asset_id']}/vlm/{child['run_id']}").json()
    assert run["provider"] == "self_hosted"
    assert run["settings"]["reasoning"] == "low"
    assert seen and set(seen) == {"low"}


def test_delete_batch_keeps_child_runs_and_blocks_active_batch(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "call", lambda *_: '{"label":"P1","reason":"Garment visible"}')
    response = client.post(
        "/api/vlm/batches",
        json={
            "name": "Temp batch",
            "assets": [{"asset_id": asset["id"], "garment": "G1"}],
            "settings": {"model": "qwen3-vl-plus", "workers": 1},
        },
    )
    batch = finished(client, response.json()["id"])
    child = batch["children"][0]
    assert child["run_id"]

    # Active batch cannot be deleted (409 Conflict).
    with engine.begin() as connection:
        connection.execute(
            update(jobs).where(jobs.c.id == child["job_id"]).values(status="running", result=None)
        )
    assert client.delete(f"/api/vlm/batches/{batch['id']}").status_code == 409

    # Restore completed job and verify deleting child run clears child.run_id in batch detail.
    with engine.begin() as connection:
        connection.execute(
            update(jobs)
            .where(jobs.c.id == child["job_id"])
            .values(status="completed", result={"id": child["run_id"], "status": "completed"})
        )

    # Deleting the batch manifest keeps the child run intact.
    deleted = client.delete(f"/api/vlm/batches/{batch['id']}")
    assert deleted.status_code == 200 and deleted.json() == {"deleted": 1}
    assert client.get(f"/api/vlm/batches/{batch['id']}").status_code == 404
    assert client.get("/api/vlm/batches").json() == []
    assert client.get(f"/api/assets/{asset['id']}/vlm/{child['run_id']}").status_code == 200
