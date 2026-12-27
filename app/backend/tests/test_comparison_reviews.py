import copy
import csv
import io
import uuid

import pytest


def snapshot():
    a = {
        "video_id": "a.mp4",
        "source_hash": "review-test-hash",
        "duration_ms": 2000,
        "labels_version": "test",
        "source_kind": "human",
        "intervals": [{"start_ms": 0, "end_ms": 2000, "phase": "P0"}],
    }
    b = copy.deepcopy(a)
    b["video_id"] = "b.mp4"
    b["intervals"] = [
        {"start_ms": 0, "end_ms": 1000, "phase": "P1"},
        {"start_ms": 1000, "end_ms": 2000, "phase": "P0"},
    ]

    def source(record, name):
        return {
            "name": name,
            "source_label": "test.json",
            "video_id": record["video_id"],
            "source_kind": "human",
            "labels_version": "test",
        }

    return {
        "name": "Review test",
        "slot_a": {"name": "A", "sourceLabel": "a.json", "records": [a]},
        "slot_b": {"name": "B", "sourceLabel": "b.json", "records": [b]},
        "review_notes": [
            {
                "id": str(uuid.uuid4()),
                "source_hash": a["source_hash"],
                "start_ms": 0,
                "end_ms": 1000,
                "phase_a": "P0",
                "phase_b": "P1",
                "side_a": source(a, "A"),
                "side_b": source(b, "B"),
                "issue_type": "boundary_timing",
                "assessment": "uncertain",
                "comment": '=人工复核, "边界"\nneeds context',
                "reviewer": "QA",
                "created_at": "2026-01-01T10:00:00Z",
                "updated_at": "2026-01-01T10:00:00Z",
            }
        ],
    }


def test_notes_persist_update_copy_delete_and_legacy_compatibility(client):
    body = snapshot()
    created = client.post("/api/comparisons", json=body).json()
    url = "/api/comparisons/" + created["id"]
    note = client.get(url).json()["review_notes"][0]
    assert note["comment"] == body["review_notes"][0]["comment"]
    body["review_notes"][0]["comment"] = "edited"
    assert client.put(url, json=body).status_code == 200
    copied = client.post("/api/comparisons", json=body).json()
    assert (
        client.get("/api/comparisons/" + copied["id"]).json()["review_notes"][0]["comment"]
        == "edited"
    )
    body["review_notes"] = []
    assert client.put(url, json=body).status_code == 200
    assert client.get(url).json()["review_notes"] == []
    assert client.get("/api/comparisons/" + copied["id"]).json()["review_notes"]
    del body["review_notes"]
    assert client.post("/api/comparisons", json=body).status_code == 200


def test_review_exports_current_view_with_flat_csv_and_provenance(client):
    body = snapshot()
    before = copy.deepcopy(body)
    payload = {"snapshot": body}
    json_response = client.post("/api/comparisons/reviews/export?format=json", json=payload)
    assert json_response.status_code == 200
    value = json_response.json()
    assert value["schema_version"] == 1 and value["kind"] == "comparison_diff_review_export"
    assert value["comparison_id"] is None
    assert value["note_count"] == 1
    note = value["notes"][0]
    assert note["anchor_status"] == "current"
    assert note["start_s"] == 0 and note["end_s"] == 1 and note["duration_ms"] == 1000
    assert note["side_b"]["video_id"] == "b.mp4"
    response = client.post("/api/comparisons/reviews/export?format=csv", json=payload)
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert len(rows) == 1
    assert rows[0]["a_video_id"] == "a.mp4" and rows[0]["b_video_id"] == "b.mp4"
    assert rows[0]["comment"] == "'" + body["review_notes"][0]["comment"]
    assert rows[0]["id"] == note["id"] and rows[0]["anchor_status"] == "current"
    assert body == before
    assert client.get("/api/comparisons").json() == []  # Export never saves or changes inputs.


@pytest.mark.parametrize("change", ["range", "source", "run", "phase"])
def test_stale_notes_are_preserved_and_flagged(client, change):
    body = snapshot()
    record = body["slot_b"]["records"][0]
    if change == "range":
        record["intervals"][0]["end_ms"] = 1100
        record["intervals"][1]["start_ms"] = 1100
    elif change == "source":
        record["source_hash"] = "different-hash"
    elif change == "run":
        record["run_id"] = "new-run"
    else:
        record["intervals"][0]["phase"] = "P2"
    value = client.post(
        "/api/comparisons/reviews/export?format=json", json={"snapshot": body}
    ).json()
    assert value["notes"][0]["anchor_status"] == "stale"
    assert value["notes"][0]["comment"] == body["review_notes"][0]["comment"]


def test_invalid_notes_rejected_without_overwriting_saved_snapshot(client):
    body = snapshot()
    created = client.post("/api/comparisons", json=body).json()
    url = "/api/comparisons/" + created["id"]
    for key, invalid in [
        ("comment", "x" * 8001),
        ("end_ms", 0),
        ("issue_type", "bad"),
        ("assessment", "bad"),
        ("updated_at", "yesterday"),
    ]:
        changed = copy.deepcopy(body)
        changed["review_notes"][0][key] = invalid
        assert client.put(url, json=changed).status_code == 422
    changed = copy.deepcopy(body)
    changed["review_notes"].append(copy.deepcopy(changed["review_notes"][0]))
    assert client.put(url, json=changed).status_code == 422
    assert (
        client.get(url).json()["review_notes"][0]["comment"] == body["review_notes"][0]["comment"]
    )
    body["review_notes"] = []
    assert (
        client.post(
            "/api/comparisons/reviews/export?format=json", json={"snapshot": body}
        ).status_code
        == 400
    )


@pytest.mark.parametrize("comment", [None, "", "  "])
def test_ignorable_assessment_with_optional_comment_roundtrips(client, comment):
    body = snapshot()
    note = body["review_notes"][0]
    note["assessment"] = "ignorable"
    if comment is None:
        note.pop("comment")
    else:
        note["comment"] = comment
    response = client.post("/api/comparisons", json=body)
    assert response.status_code == 200
    saved = client.get("/api/comparisons/" + response.json()["id"]).json()
    assert saved["review_notes"][0]["comment"] == ""
    assert saved["review_notes"][0]["assessment"] == "ignorable"
    for fmt in ("json", "csv"):
        result = client.post(
            "/api/comparisons/reviews/export?format=" + fmt, json={"snapshot": body}
        )
        assert result.status_code == 200
        if fmt == "json":
            value = result.json()["notes"][0]
        else:
            value = next(csv.DictReader(io.StringIO(result.content.decode("utf-8-sig"))))
        assert value["comment"] == ""
        assert value["assessment"] == "ignorable"
