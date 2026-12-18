import json
import time

from devworkspace import vlm, vlm_tiles
from devworkspace.storage import WORK


def wait(client, job):
    for _ in range(200):
        job = client.get("/api/jobs/" + job["id"]).json()
        if job["status"] not in {"queued", "running"}:
            return job
        time.sleep(0.05)
    return job


def test_tiles_cut_at_segment_midpoints_and_keep_each_boundary_inside():
    draft = [("P0", 0, 10000), ("P2", 10000, 14000), ("P3", 14000, 60000), ("P4", 60000, 70000)]
    tiles = vlm_tiles.tile_spans(draft, 70000)
    # Cuts at 12.0 s and 37.0 s; tiles over 20 s are split evenly.
    assert tiles == [
        (0, 12000),
        (12000, 24500),
        (24500, 37000),
        (37000, 53500),
        (53500, 70000),
    ]
    for boundary in (10000, 14000, 60000):
        assert any(a < boundary < b for a, b in tiles)
    assert vlm_tiles.tile_spans([("P0", 0, 5000)], 5000) == [(0, 5000)]


def test_draft_spans_are_contiguous_on_the_grid():
    segments = [
        {"label": "P0", "start_s": 0.3, "end_s": 2.04, "reason": "r"},
        {"label": "P2", "start_s": 2.04, "end_s": 5.0, "reason": "r"},
    ]
    assert vlm_tiles.draft_spans(segments, 6000) == [("P0", 0, 2000), ("P2", 2000, 6000)]


def test_tile_frames_are_about_half_a_second_apart_and_bounded():
    by_time = {t: {} for t in range(0, 100_000, 100)}
    times, step = vlm_tiles.tile_times(10_000, 18_500, by_time)
    assert step == 500 and times[0] == 10_000 and times[-1] == 18_400
    times, _ = vlm_tiles.tile_times(0, 20_000, by_time)
    assert len(times) <= vlm_tiles.TILE_MAX_FRAMES + 1
    times, _ = vlm_tiles.tile_times(0, 1_500, by_time)
    assert len(times) >= vlm_tiles.TILE_MIN_FRAMES


def test_splice_relabels_moves_and_drops_out_of_tile_changes():
    segments = [
        {"label": "P5", "start_s": 12.0, "end_s": 15.0, "reason": "smooth"},
        {"label": "P6", "start_s": 15.04, "end_s": 20.0, "reason": "button"},
        {"label": "P5", "start_s": 21.0, "end_s": 22.0, "reason": "after the tile"},
    ]
    assert vlm_tiles.splice(segments, 12_000, 20_000) == [
        ("P5", 12_000, 15_000, "smooth"),
        ("P6", 15_000, 20_000, "button"),
    ]
    assert vlm_tiles.validate_tile(12.0, 20.0)({"segments": segments}) is not None


def test_coarse_tiles_run_rewrites_each_tile_and_keeps_stage1_on_disk(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    url = f"/api/assets/{asset['id']}/vlm"
    tiles = []

    def fake(model, content):
        text = content[0]["text"]
        if "Now look closely at the part" not in text:
            return json.dumps(
                {
                    "segments": [
                        {"label": "P0", "start_s": 0.0, "end_s": 0.6, "reason": "idle"},
                        {"label": "P1", "start_s": 0.6, "end_s": 1.0, "reason": "grab"},
                        {"label": "P2", "start_s": 1.0, "end_s": 1.4, "reason": "orient"},
                    ]
                }
            )
        tiles.append(text)
        assert "- 0.0-0.6 s: P0" in text  # The whole Stage 1 draft is shown.
        if "from t=0.0 s" in text:
            return json.dumps(
                {
                    "segments": [
                        {"label": "P0", "start_s": 0.0, "end_s": 0.4, "reason": "idle"},
                        {"label": "P1", "start_s": 0.4, "end_s": 0.8, "reason": "grab"},
                    ]
                }
            )
        return json.dumps(
            {
                "segments": [
                    {"label": "P1", "start_s": 0.8, "end_s": 1.1, "reason": "grab"},
                    {"label": "P3", "start_s": 1.1, "end_s": 1.4, "reason": "orient"},
                ]
            }
        )

    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "call", fake)
    job = wait(client, client.post(url, json={"mode": "coarse_tiles", "garment": "G1"}).json())
    assert job["status"] == "completed", job
    assert job["result"]["mode"] == "coarse_tiles"
    assert job["result"]["counts"] == {"valid": 3, "invalid_output": 0, "request_failed": 0}
    assert len(tiles) == 2  # Cut at the midpoint of P1 (0.8 s).

    run = client.get(f"{url}/{job['result']['id']}").json()
    end = run["phases"][-1]["end_ms"]
    assert run["phases"] == [
        {"label": "P0", "start_ms": 0, "end_ms": 400},
        {"label": "P1", "start_ms": 400, "end_ms": 1100},
        {"label": "P3", "start_ms": 1100, "end_ms": end},
    ]
    saved = json.loads((WORK / "vlm" / asset["id"] / f"{run['id']}.json").read_text())
    assert "P2" in saved["windows"][0]["stage1"]["raw"]
    assert saved["windows"][-1]["draft"][-1][0] == "P2"


def test_coarse_tiles_keeps_the_draft_where_a_tile_fails(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    url = f"/api/assets/{asset['id']}/vlm"

    def fake(model, content):
        text = content[0]["text"]
        if "Now look closely at the part" not in text:
            return json.dumps(
                {
                    "segments": [
                        {"label": "P0", "start_s": 0.0, "end_s": 0.6, "reason": "idle"},
                        {"label": "P1", "start_s": 0.6, "end_s": 1.4, "reason": "grab"},
                    ]
                }
            )
        raise RuntimeError("tile timeout")

    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "call", fake)
    job = wait(client, client.post(url, json={"mode": "coarse_tiles", "garment": "G1"}).json())
    assert job["status"] == "completed", job
    assert job["result"]["status"] == "partially_completed"
    assert job["result"]["counts"] == {"valid": 1, "invalid_output": 0, "request_failed": 1}
    run = client.get(f"{url}/{job['result']['id']}").json()
    assert [p["label"] for p in run["phases"]] == ["P0", "P1"]
    assert run["phases"][0] == {"label": "P0", "start_ms": 0, "end_ms": 600}
