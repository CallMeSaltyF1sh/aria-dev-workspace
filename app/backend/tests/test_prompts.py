import json
import time

from conftest import PROMPTS
from devworkspace import prompts, vlm

LEGACY = """You are analysing a short clip from an egocentric (first-person) video.
The camera wearer is dressing a mannequin with a {garment}.
The clip is shown as {n} frames in time order, one every {step:g} s. Each frame is preceded
by its timestamp. The frame marked [TARGET] is at t={target:.2f} s; the other frames are
context only.

Classify the action at the TARGET frame into exactly one phase:
{phases}

Use the context frames to judge how the hands and the garment are moving,
but label only what happens at the TARGET frame.
Base your answer only on what is visible in the frames.

Return only a JSON object in this format:
{{"label": "P0" | "P1" | "P2" | "P3" | "P4" | "unclear",
 "reason": "<one short sentence describing the visible action at the TARGET frame>"}}"""


def draft(client, **changes):
    v2 = client.get("/api/prompts/v2").json()
    return {
        "based_on": "v2",
        "name": "Stricter P1",
        "note": "",
        **{key: v2[key] for key in ("context", "phases", "guidance")},
        **changes,
    }


def test_v1_is_the_prompt_runs_used_before_versions(client):
    v1 = client.get("/api/prompts/v1").json()
    assert v1["template"] == LEGACY
    # Runs saved before versions recorded only this hash.
    assert v1["hash"] == "ad9618fe50c4"
    assert "mannequin with a zip-up jacket" in v1["example"]
    assert "[TARGET] is at t=12.30 s" in v1["example"]
    assert [p["id"] for p in client.get("/api/prompts").json()] == ["v5", "v4", "v3", "v2", "v1"]
    assert client.get("/api/prompts/v9").status_code == 404
    assert client.get("/api/prompts/..%2Fsecrets").status_code == 404


def test_new_version_is_a_new_file_and_v1_is_untouched(client):
    before = (PROMPTS / "v2.json").read_bytes()
    guidance = draft(client)["guidance"] + "\nIf the garment is still in hand, it is not P4."
    body = draft(client, guidance=guidance, note="P2 vs P4")
    preview = client.post(
        "/api/prompts/preview",
        json={k: body[k] for k in ("context", "phases", "guidance")},
    ).json()
    assert "it is not P4" in preview["example"]
    created = client.post("/api/prompts", json=body).json()
    assert created["id"] == "v6" and created["based_on"] == "v2"
    assert created["hash"] == preview["hash"] != prompts.get("v2")["hash"]
    assert json.loads((PROMPTS / "v6.json").read_text())["note"] == "P2 vs P4"
    assert (PROMPTS / "v2.json").read_bytes() == before
    assert [p["id"] for p in client.get("/api/prompts").json()] == ["v6", "v5", "v4", "v3", "v2", "v1"]
    # Saving the same wording again is refused.
    response = client.post("/api/prompts", json=body | {"name": "Again"})
    assert response.status_code == 400 and "identical to v6" in response.json()["detail"]


def test_invalid_wording_is_refused(client):
    cases = [
        ({"context": "Dressing a {garment} in {room}."}, "no other braces"),
        (
            {"phases": "P0 idle\nP1 locate\nP2 grab\nP3 turn\nP4 place\nP5 adjust\nP6 fasten"},
            "unclear",
        ),
        ({"phases": "P0 idle\nP1 locate\nP2 grab\nP3 turn\nP4 place\nunclear"}, "P5"),
        ({"phases": "{P0} idle"}, "braces"),
        ({"guidance": "   "}, "empty"),
    ]
    for change, message in cases:
        response = client.post("/api/prompts", json=draft(client, **change))
        assert response.status_code == 400, change
        assert message in response.json()["detail"]
    assert client.post("/api/prompts", json=draft(client, based_on="v7")).status_code == 404
    assert not (PROMPTS / "v6.json").exists()


def test_run_uses_the_chosen_version(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    phases = draft(client)["phases"].replace("Acquire Garment", "Grab Garment")
    client.post("/api/prompts", json=draft(client, phases=phases))
    sent = []

    def fake(model, content):
        sent.append(content[0]["text"])
        return json.dumps({"label": "P6", "reason": "r"})

    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "call", fake)
    url = f"/api/assets/{asset['id']}/vlm"
    for body, expected in (({}, "v6"), ({"prompt_id": "v1"}, "v1")):
        sent.clear()
        job = client.post(url, json={"garment": "G1", "step_ms": 1000} | body).json()
        for _ in range(200):
            job = client.get("/api/jobs/" + job["id"]).json()
            if job["status"] not in {"queued", "running"}:
                break
            time.sleep(0.05)
        assert job["status"] == "completed", job
        assert job["result"]["settings"]["prompt_id"] == expected
        assert ("Grab Garment" in sent[0]) == (expected == "v6")
        assert "button-up shirt" in sent[0]
    response = client.post(url, json={"garment": "G1", "prompt_id": "v9"})
    assert response.status_code == 404
    assert prompts.latest() == "v6"


def test_prompt_preview_and_vlm_run_preview_support_two_stage_and_slide(client, video):
    asset = client.post("/api/scan").json()["assets"][0]
    detail = client.get("/api/prompts/v3").json()
    assert "segments" in detail["example_coarse"]
    assert "Allow genuine phase reversals" in detail["example_coarse"]
    assert "global progression from start to finish" not in detail["example_coarse"]
    assert "transition_s" in detail["example_boundary"]
    assert "TARGET" in detail["example"]

    two_stage = client.post(
        f"/api/assets/{asset['id']}/vlm/preview-prompt",
        json={"mode": "two_stage", "garment": "G1"},
    )
    assert two_stage.status_code == 200, two_stage.text
    body = two_stage.json()
    assert body["mode"] == "two_stage"
    assert body["garment"] == "G1"
    assert [s["key"] for s in body["stages"]] == ["coarse", "boundary"]
    assert "button-up shirt" in body["stages"][0]["text"]
    assert '"segments"' in body["stages"][0]["text"]
    assert "button-up shirt" in body["stages"][1]["text"]
    assert '"transition_s"' in body["stages"][1]["text"]

    slide = client.post(
        f"/api/assets/{asset['id']}/vlm/preview-prompt",
        json={"mode": "slide", "garment": "G5", "step_ms": 500, "context_ms": 1000},
    )
    assert slide.status_code == 200, slide.text
    sbody = slide.json()
    assert [s["key"] for s in sbody["stages"]] == ["slide"]
    assert "belted coat" in sbody["stages"][0]["text"]
    assert "5 frames" in sbody["stages"][0]["text"]


def test_all_garment_ids_expand_to_descriptive_prompt_text():
    v2 = prompts.get("v2")
    expected = {
        "G1": "button-up shirt",
        "G2": "zip-up jacket",
        "G3": "short-sleeve T-shirt",
        "G4": "tie-front cardigan",
        "G5": "belted coat",
    }
    for garment_id, phrase in expected.items():
        rendered = prompts.render(v2, garment=garment_id, n=5, step=0.5, target=1.0)
        assert f"with a {phrase}." in rendered
        assert f"the {phrase}" in rendered
        assert garment_id not in rendered
