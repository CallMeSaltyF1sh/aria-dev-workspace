import copy

from fastapi.testclient import TestClient

from devworkspace.main import app
from devworkspace.storage import WORK


def payload():
    record = {
        "video_id": "sample.mp4",
        "source_hash": "synthetic-hash",
        "duration_ms": 1000,
        "labels_version": "test",
        "intervals": [{"start_ms": 0, "end_ms": 1000, "phase": "P0"}],
        "source_kind": "human",
    }
    return {
        "name": "  Pilot comparison  ",
        "slot_a": {"name": "A", "sourceLabel": "a.json", "records": [record]},
        "slot_b": {"name": "B", "sourceLabel": "Local", "records": [copy.deepcopy(record)]},
        "page_size": 15,
        "page": 2,
        "selected_key": "chosen",
    }


def test_comparison_snapshot_crud_persists_across_restart(client):
    body = payload()
    result = client.post("/api/comparisons", json=body)
    assert result.status_code == 200
    summary = result.json()
    assert summary["name"] == "Pilot comparison"
    assert summary["count_a"] == summary["count_b"] == 1
    snapshot_id = summary["id"]
    assert (WORK / "comparisons" / f"{snapshot_id}.json").exists()
    body["slot_a"]["records"][0]["intervals"][0]["phase"] = "P1"
    with TestClient(app) as restarted:
        saved = restarted.get("/api/comparisons/" + snapshot_id).json()
        assert saved["slot_a"]["records"][0]["intervals"][0]["phase"] == "P0"
        assert saved["page_size"] == 15 and saved["page"] == 2
        assert saved["selected_key"] == "chosen"
        assert restarted.get("/api/comparisons").json()[0] == summary
    assert client.delete("/api/comparisons/" + snapshot_id).status_code == 200
    assert client.get("/api/comparisons/" + snapshot_id).status_code == 404
    assert client.get("/api/comparisons").json() == []
    assert client.delete("/api/comparisons/not-an-id").status_code == 404


def test_comparison_rejects_empty_or_invalid_snapshots(client):
    for key, value in [("name", "  "), ("page_size", 7), ("page", 0)]:
        body = payload()
        body[key] = value
        assert client.post("/api/comparisons", json=body).status_code == 422
    body = payload()
    body["slot_a"]["records"] = []
    assert client.post("/api/comparisons", json=body).status_code == 422
    body = payload()
    body["slot_b"]["records"][0]["intervals"][0]["end_ms"] = 0
    assert client.post("/api/comparisons", json=body).status_code == 422
    assert client.get("/api/comparisons/not-an-id").status_code == 404
