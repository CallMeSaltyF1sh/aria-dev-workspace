import json
import time

from devworkspace import vlm, vlm_p1
from devworkspace.storage import WORK


def wait(client, job):
    for _ in range(200):
        job = client.get("/api/jobs/" + job["id"]).json()
        if job["status"] not in {"queued", "running"}:
            return job
        time.sleep(0.05)
    return job


def test_search_covers_the_time_before_placing_plus_a_margin():
    draft = [("P0", 0, 3000), ("P2", 3000, 30000), ("P4", 30000, 40000), ("P6", 40000, 50000)]
    # Up to the first P4 (30.0 s) + 2.0 s, split into tiles of at most 20 s.
    assert vlm_p1.search_tiles(draft, 50000) == [(0, 16000), (16000, 32000)]
    assert vlm_p1.search_tiles([("P0", 0, 5000)], 5000) == [(0, 5000)]


def test_overlay_only_replaces_phases_before_placing():
    draft = [("P0", 0, 1000), ("P3", 1000, 2000), ("P4", 2000, 3000)]
    found = [(500, 1500, "feels for the mannequin"), (2200, 2600, "touches a shoulder")]
    assert vlm_p1.overlay(draft, found, 3000) == [
        ("P0", 0, 500, None),
        ("P1", 500, 1500, "feels for the mannequin"),
        ("P3", 1500, 2000, None),
        ("P4", 2000, 3000, None),
    ]
    assert vlm_p1.overlay(draft, [], 3050)[-1] == ("P4", 2000, 3050, None)


def test_p0_between_dressing_phases_takes_the_phase_before_it():
    draft = [("P0", 0, 1000), ("P4", 1000, 2000), ("P6", 2000, 3000), ("P0", 3000, 9000)]
    draft += [("P6", 9000, 9500), ("P0", 9500, 10000)]
    filled = vlm_p1.fill_mid_p0(draft)
    assert [span[0] for span in filled] == ["P0", "P4", "P6", "P6", "P6", "P0"]
    assert vlm_p1.overlay(filled, [], 10000) == [
        ("P0", 0, 1000, None),
        ("P4", 1000, 2000, None),
        ("P6", 2000, 9500, None),
        ("P0", 9500, 10000, None),
    ]


def test_p1_answer_must_stay_inside_the_part_shown():
    validate = vlm_p1.validate_p1(0.0, 10.0)
    assert validate({"p1": []}) is None
    assert validate({"p1": [{"start_s": 1.0, "end_s": 3.0, "reason": "reach"}]}) is None
    assert validate({"p1": [{"start_s": 14.0, "end_s": 16.0, "reason": "reach"}]}) is not None
    assert validate({"segments": []}) is not None


def stage1(text):
    return "Now look closely at the part" not in text


def test_coarse_p1_adds_p1_and_keeps_every_other_stage1_label(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    url = f"/api/assets/{asset['id']}/vlm"
    searches = []

    def fake(model, content):
        text = content[0]["text"]
        if stage1(text):
            return json.dumps(
                {
                    "segments": [
                        {"label": "P0", "start_s": 0.0, "end_s": 0.4, "reason": "idle"},
                        {"label": "P2", "start_s": 0.4, "end_s": 0.8, "reason": "grab"},
                        {"label": "P4", "start_s": 0.8, "end_s": 1.4, "reason": "place"},
                    ]
                }
            )
        searches.append(text)
        assert "Your only task is to find every interval" in text
        return json.dumps(
            {
                "p1": [
                    {"start_s": 0.2, "end_s": 0.6, "reason": "feels for the mannequin"},
                    {"start_s": 0.9, "end_s": 1.2, "reason": "touches a shoulder"},
                ]
            }
        )

    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "call", fake)
    job = wait(client, client.post(url, json={"mode": "coarse_p1", "garment": "G1"}).json())
    assert job["status"] == "completed", job
    assert job["result"]["mode"] == "coarse_p1"
    assert job["result"]["counts"] == {"valid": 2, "invalid_output": 0, "request_failed": 0}
    assert len(searches) == 1

    run = client.get(f"{url}/{job['result']['id']}").json()
    end = run["phases"][-1]["end_ms"]
    assert run["phases"] == [
        {"label": "P0", "start_ms": 0, "end_ms": 200},
        {"label": "P1", "start_ms": 200, "end_ms": 600},
        {"label": "P2", "start_ms": 600, "end_ms": 800},
        {"label": "P4", "start_ms": 800, "end_ms": end},
    ]
    saved = json.loads((WORK / "vlm" / asset["id"] / f"{run['id']}.json").read_text())
    assert "P2" in saved["windows"][0]["stage1"]["raw"]
    assert saved["windows"][0]["stage2"][0]["p1"][0][:2] == [200, 600]


def test_coarse_p1_keeps_stage1_when_the_search_fails(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    url = f"/api/assets/{asset['id']}/vlm"

    def fake(model, content):
        if stage1(content[0]["text"]):
            return json.dumps(
                {
                    "segments": [
                        {"label": "P0", "start_s": 0.0, "end_s": 0.6, "reason": "idle"},
                        {"label": "P3", "start_s": 0.6, "end_s": 1.4, "reason": "orient"},
                    ]
                }
            )
        raise RuntimeError("search timeout")

    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "call", fake)
    job = wait(client, client.post(url, json={"mode": "coarse_p1", "garment": "G1"}).json())
    assert job["status"] == "completed", job
    assert job["result"]["status"] == "partially_completed"
    run = client.get(f"{url}/{job['result']['id']}").json()
    assert [p["label"] for p in run["phases"]] == ["P0", "P3"]
    assert run["phases"][0] == {"label": "P0", "start_ms": 0, "end_ms": 600}
