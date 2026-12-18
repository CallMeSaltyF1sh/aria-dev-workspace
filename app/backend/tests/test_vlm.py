import io
import json
import time
import zipfile
import pytest

from devworkspace import vlm
from devworkspace.storage import WORK


def wait(client, job):
    for _ in range(200):
        current = client.get("/api/jobs/" + job["id"]).json()
        if current["status"] not in {"queued", "running"}:
            return current
        time.sleep(0.05)
    raise AssertionError("VLM job timeout")


def test_targets_stay_on_cached_grid():
    cells = vlm.targets(1350, 500, 1000)
    assert [c["target_ms"] for c in cells] == [300, 800, 1200]
    assert cells[0]["context_ms"] == [300, 800, 1300]  # Out-of-range context is dropped.
    assert cells[-1] == {
        "start_ms": 1000,
        "end_ms": 1350,
        "target_ms": 1200,
        "context_ms": [200, 700, 1200],
    }


def test_vlm_run_retries_invalid_output_and_saves(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    url = f"/api/assets/{asset['id']}/vlm"
    monkeypatch.setattr(vlm, "api_key", lambda: "")
    assert client.post(url, json={"garment": "G1"}).status_code == 400

    calls = []

    def fake(model, content):
        calls.append(content)
        target = next(i["text"] for i in content if i.get("text", "").endswith("[TARGET]"))
        if target.startswith("t=0.30s") and len(calls) == 1:
            return "not json"
        return json.dumps({"label": "P1" if target.startswith("t=1.20s") else "P0", "reason": "r"})

    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "call", fake)
    body = {"garment": "G1", "step_ms": 500, "context_ms": 1000, "workers": 1}
    job = wait(client, client.post(url, json=body).json())
    assert job["status"] == "completed", job
    assert job["result"]["counts"] == {"valid": 3, "invalid_output": 0, "request_failed": 0}
    assert len(calls) == 4  # One retry with a reminder after the invalid answer.
    assert "previous answer was invalid" in calls[1][-1]["text"]
    runs = client.get(url).json()
    assert [r["id"] for r in runs] == [job["result"]["id"]]
    run = client.get(f"{url}/{runs[0]['id']}").json()
    assert [w["label"] for w in run["windows"]] == ["P0", "P0", "P1"]
    assert run["prompt_id"] == "v5" and run["prompt_hash"] == vlm.prompts.get("v5")["hash"]
    assert run["prompt"]["name"] == "Manual Phase Annotation Guidelines (P0-P6, no P0 for long out-of-view work, P5 recall, brief P1)"
    end = run["windows"][-1]["end_ms"]  # Probed duration, not the -t passed to ffmpeg.
    assert run["phases"] == [
        {"label": "P0", "start_ms": 0, "end_ms": 1000},
        {"label": "P1", "start_ms": 1000, "end_ms": end},
    ]
    assert (WORK / "vlm" / asset["id"] / f"{run['id']}.json").exists()
    assert client.get(f"{url}/../../x").status_code == 404


def test_vlm_run_fails_when_every_request_fails(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]

    def broken(model, content):
        raise RuntimeError("HTTP 401: bad key")

    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "call", broken)
    job = client.post(f"/api/assets/{asset['id']}/vlm", json={"garment": "G2"}).json()
    job = wait(client, job)
    assert job["status"] == "failed"
    assert "HTTP 401" in job["error"]
    assert job["result"]["status"] == "failed"
    run_id = job["result"]["id"]
    response = client.get(f"/api/assets/{asset['id']}/vlm/{run_id}")
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "failed"
    assert result["counts"]["valid"] == 0
    assert all(w["status"] == "request_failed" and w["error"] for w in result["windows"])
    assert client.get("/api/vlm/runs").json()[0]["id"] == run_id


@pytest.mark.parametrize(
    "answer",
    [
        None,
        [],
        {"label": "other", "reason": "r"},
        {"label": "P0"},
        {"label": "P0", "reason": None},
        {"label": "P0", "reason": []},
        {"label": "P0", "reason": {}},
        {"label": "P0", "reason": 123},
        {"label": "P0", "reason": "  "},
        {"label": "P0", "reason": "x" * 2001},
        {"label": "P0", "reason": "r", "extra": True},
    ],
)
def test_answer_schema_rejects_invalid_fields(answer):
    assert vlm.validate(answer) is not None


def test_invalid_reason_is_preserved_without_breaking_result_detail(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    raw = json.dumps({"label": "P0", "reason": ["wrong type"]})
    monkeypatch.setattr(vlm, "call", lambda *_: raw)
    url = f"/api/assets/{asset['id']}/vlm"
    job = wait(client, client.post(url, json={"garment": "G1", "workers": 1}).json())
    assert job["status"] == "failed"
    response = client.get(f"{url}/{job['result']['id']}")
    assert response.status_code == 200
    value = response.json()
    assert value["counts"]["invalid_output"] == len(value["windows"])
    assert value["status"] == "failed"
    for window in value["windows"]:
        assert window["label"] == "invalid_output"
        assert window["reason"] is None
        assert window["raw"] == raw
        assert len(window["attempts"]) == 2
        assert all(a["raw"] == raw and a["error"] for a in window["attempts"])


def test_partial_failures_keep_good_windows_and_mark_partial_run(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    monkeypatch.setattr(vlm, "api_key", lambda: "test")

    def fake(_, content):
        if any(i.get("text", "").startswith("t=0.30s [TARGET]") for i in content):
            raise RuntimeError("temporary error")
        return json.dumps({"label": "P2", "reason": "visible action"})

    monkeypatch.setattr(vlm, "call", fake)
    job = wait(
        client,
        client.post(
            f"/api/assets/{asset['id']}/vlm", json={"garment": "G1", "workers": 1}
        ).json(),
    )
    assert job["status"] == "completed"
    assert job["result"]["status"] == "partially_completed"
    assert job["result"]["counts"] == {"valid": 2, "invalid_output": 0, "request_failed": 1}


def test_models_come_from_env_and_gate_runs(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setenv("VLM_MODELS", " qwen3-vl-plus, Qwen2-VL-7B-Instruct,,qwen3-vl-plus ")
    assert client.get("/api/vlm/config").json()["models"] == [
        "qwen3-vl-plus",
        "Qwen2-VL-7B-Instruct",
    ]
    response = client.post(
        f"/api/assets/{asset['id']}/vlm", json={"garment": "G1", "model": "other"}
    )
    assert response.status_code == 400
    assert "VLM_MODELS" in response.json()["detail"]
    monkeypatch.delenv("VLM_MODELS")
    assert vlm.models() == ["qwen3-vl-plus"]


def test_openrouter_models_use_their_own_key_and_url(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    monkeypatch.setattr(vlm, "api_key", lambda: "aihub")
    monkeypatch.setattr(vlm, "openrouter_key", lambda: "")
    monkeypatch.setenv("VLM_MODELS", "qwen3-vl-plus")
    monkeypatch.setenv("OPENROUTER_MODELS", "qwen/qwen3.5-9b, qwen3-vl-plus")
    assert vlm.models() == ["qwen3-vl-plus", "qwen/qwen3.5-9b"]
    assert vlm.model_route("qwen3-vl-plus")["provider"] == "aihubmix"
    response = client.post(
        f"/api/assets/{asset['id']}/vlm", json={"garment": "G1", "model": "qwen/qwen3.5-9b"}
    )
    assert response.status_code == 400
    assert "OPENROUTER_API_KEY" in response.json()["detail"]

    monkeypatch.setattr(vlm, "openrouter_key", lambda: "router")
    seen = {}

    def fake_urlopen(request, timeout):
        payload = json.loads(request.data)
        seen["url"] = request.full_url
        seen["auth"] = request.get_header("Authorization")
        seen["reasoning"] = payload["reasoning"]
        seen["max_tokens"] = payload.get("max_tokens")
        seen["temperature"] = payload.get("temperature")
        seen["top_p"] = payload.get("top_p")
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": "{}"}}]}).encode())

    monkeypatch.setattr(vlm.urllib.request, "urlopen", fake_urlopen)
    options = {o["id"]: o for o in client.get("/api/vlm/config").json()["model_options"]}
    assert options["qwen/qwen3.5-9b"]["provider"] == "openrouter"
    assert options["qwen/qwen3.5-9b"]["reasoning"] is True
    assert options["qwen3-vl-plus"]["reasoning"] is False
    assert vlm.call("qwen/qwen3.5-9b", []) == "{}"
    assert seen == {
        "url": vlm.OPENROUTER_URL,
        "auth": "Bearer router",
        "reasoning": {"enabled": False},
        "max_tokens": vlm.OPENROUTER_DEFAULT_MAX_TOKENS,
        "temperature": 0,
        "top_p": None,
    }
    assert vlm.call("qwen/qwen3.5-9b", [], reasoning="low") == "{}"
    assert seen["reasoning"] == {"effort": "low"}
    assert seen["max_tokens"] == 8192
    assert seen["temperature"] == 0.6
    assert seen["top_p"] == 0.95
    assert vlm.call("qwen/qwen3.5-9b", [], reasoning="medium") == "{}"
    assert seen["reasoning"] == {"effort": "medium"}
    assert seen["max_tokens"] == 16384
    assert seen["temperature"] == 0.6
    assert seen["top_p"] == 0.95


def test_self_hosted_models_need_url_and_switch_thinking(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    monkeypatch.setenv("SELF_HOSTED_MODELS", "Qwen/Qwen3.5-9B")
    monkeypatch.delenv("SELF_HOSTED_API_URL", raising=False)
    response = client.post(
        f"/api/assets/{asset['id']}/vlm", json={"garment": "G1", "model": "Qwen/Qwen3.5-9B"}
    )
    assert response.status_code == 400
    assert "SELF_HOSTED_API_URL" in response.json()["detail"]

    monkeypatch.setenv("SELF_HOSTED_API_URL", "http://127.0.0.1:18000/v1/chat/completions")
    assert "Qwen/Qwen3.5-9B" in vlm.models()
    options = {o["id"]: o for o in client.get("/api/vlm/config").json()["model_options"]}
    assert options["Qwen/Qwen3.5-9B"]["provider"] == "self_hosted"
    assert options["Qwen/Qwen3.5-9B"]["configured"] is True
    seen = {}

    def fake_urlopen(request, timeout):
        payload = json.loads(request.data)
        seen.update(
            url=request.full_url,
            kwargs=payload["chat_template_kwargs"],
            reasoning=payload.get("reasoning"),
            response_format=payload.get("response_format"),
            max_tokens=payload.get("max_tokens"),
            temperature=payload["temperature"],
        )
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": "{}"}}]}).encode())

    monkeypatch.setattr(vlm.urllib.request, "urlopen", fake_urlopen)
    assert vlm.call("Qwen/Qwen3.5-9B", []) == "{}"
    assert seen == {
        "url": "http://127.0.0.1:18000/v1/chat/completions",
        "kwargs": {"enable_thinking": False},
        "reasoning": None,
        "response_format": None,
        "max_tokens": None,
        "temperature": 0,
    }
    assert vlm.call("Qwen/Qwen3.5-9B", [], reasoning="low") == "{}"
    assert seen["kwargs"] == {"enable_thinking": True}
    assert seen["max_tokens"] == 8192
    assert seen["temperature"] == 0.6


def test_concurrent_cache_builds_share_one_result(client, video):
    from concurrent.futures import ThreadPoolExecutor

    from devworkspace import frame_sets
    from devworkspace.storage import asset_row

    asset = asset_row(client.post("/api/scan").json()["assets"][0]["id"])
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda _: frame_sets.generate(asset, {"width": 160}), range(3)))
    assert len({r["id"] for r in results}) == 1
    assert all(len(r["frames"]) == 14 for r in results)


def test_call_does_not_wait_after_the_last_attempt(monkeypatch):
    import urllib.error

    sleeps = []

    def offline(*_, **__):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(vlm.urllib.request, "urlopen", offline)
    monkeypatch.setattr(vlm.time, "sleep", sleeps.append)
    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    try:
        vlm.call("qwen3-vl-plus", [], retries=3)
    except RuntimeError as error:
        assert "offline" in str(error)
    else:
        raise AssertionError("call should fail")
    assert sleeps == [3, 6]


def test_all_runs_lists_runs_from_every_recording(client, video, monkeypatch):
    import shutil

    shutil.copyfile(video, video.with_name("second.mp4"))
    assets = client.post("/api/scan").json()["assets"]
    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(
        vlm, "call", lambda model, content: json.dumps({"label": "P0", "reason": "r"})
    )
    body = {"garment": "G1", "step_ms": 1000, "context_ms": 0, "workers": 1}
    for asset in assets:
        job = wait(client, client.post(f"/api/assets/{asset['id']}/vlm", json=body).json())
        assert job["status"] == "completed", job
    items = client.get("/api/vlm/runs").json()
    assert [i["video_id"] for i in items] == ["second.mp4", "sample.mp4"]  # Newest first.
    assert all(i["prompt_id"] == "v5" and i["counts"]["valid"] == 2 for i in items)
    assert "agreement" not in items[0]


def test_two_stage_run_refines_boundaries_to_tenth_second(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    url = f"/api/assets/{asset['id']}/vlm"
    calls = []

    def fake(model, content):
        calls.append(content[0]["text"])
        if (
            "Segment the full timeline" in content[0]["text"]
            or "full recording" in content[0]["text"]
        ):
            return json.dumps(
                {
                    "segments": [
                        {"label": "P0", "start_s": 0.0, "end_s": 0.6, "reason": "idle"},
                        {"label": "P1", "start_s": 0.6, "end_s": 1.0, "reason": "grab"},
                        {"label": "P2", "start_s": 1.0, "end_s": 1.4, "reason": "orient"},
                    ]
                }
            )
        if "from P0 to P1" in content[0]["text"]:
            return json.dumps({"transition_s": 0.4, "reason": "hand touches cloth"})
        return json.dumps({"transition_s": 0.9, "reason": "unfolding starts"})

    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "call", fake)
    job = wait(client, client.post(url, json={"mode": "two_stage", "garment": "G1"}).json())
    assert job["status"] == "completed", job
    assert job["result"]["mode"] == "two_stage"
    assert job["result"]["counts"] == {"valid": 3, "invalid_output": 0, "request_failed": 0}
    assert len(calls) == 3  # 1 coarse + 2 boundary refinements.

    run = client.get(f"{url}/{job['result']['id']}").json()
    assert run["mode"] == "two_stage"
    end = run["phases"][-1]["end_ms"]
    assert run["phases"] == [
        {"label": "P0", "start_ms": 0, "end_ms": 400},
        {"label": "P1", "start_ms": 400, "end_ms": 900},
        {"label": "P2", "start_ms": 900, "end_ms": end},
    ]
    assert "hand touches cloth" in run["windows"][1]["reason"]
    assert client.get("/api/vlm/runs").json()[0]["mode"] == "two_stage"


def test_two_stage_falls_back_to_coarse_on_boundary_failure(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    url = f"/api/assets/{asset['id']}/vlm"

    def fake(model, content):
        if "full recording" in content[0]["text"]:
            return json.dumps(
                {
                    "segments": [
                        {"label": "P0", "start_s": 0.0, "end_s": 0.6, "reason": "idle"},
                        {"label": "P1", "start_s": 0.6, "end_s": 1.4, "reason": "grab"},
                    ]
                }
            )
        raise RuntimeError("boundary timeout")

    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "call", fake)
    job = wait(client, client.post(url, json={"mode": "two_stage", "garment": "G1"}).json())
    assert job["status"] == "completed", job
    assert job["result"]["status"] == "partially_completed"
    assert job["result"]["counts"] == {"valid": 1, "invalid_output": 0, "request_failed": 1}
    run = client.get(f"{url}/{job['result']['id']}").json()
    assert run["phases"][0] == {"label": "P0", "start_ms": 0, "end_ms": 600}


def test_vlm_progress_records_live_events_usage_and_retries(client, video, monkeypatch):
    import urllib.error

    asset = client.post("/api/scan").json()["assets"][0]
    url = f"/api/assets/{asset['id']}/vlm"
    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "_sleep", lambda *_: None)

    calls = {"n": 0}

    def fake_urlopen(request, timeout):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.URLError("temporary hiccup")
        body = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "segments": [
                                    {"label": "P0", "start_s": 0.0, "end_s": 1.4, "reason": "idle"}
                                ]
                            }
                        ),
                        "reasoning": "checked frames carefully",
                    }
                }
            ],
            "usage": {
                "prompt_tokens": 500,
                "completion_tokens": 25,
                "completion_tokens_details": {"reasoning_tokens": 12},
            },
        }
        return io.BytesIO(json.dumps(body).encode())

    monkeypatch.setattr(vlm.urllib.request, "urlopen", fake_urlopen)
    job = wait(client, client.post(url, json={"mode": "two_stage", "garment": "G1"}).json())
    assert job["status"] == "completed", job
    events = job["progress"]["events"]
    assert [e["kind"] for e in events] == ["start", "retry", "valid"]
    assert "temporary hiccup" in events[1]["error"]
    assert events[2]["usage"]["reasoning_tokens"] == 12
    assert events[2]["reasoning"] == "checked frames carefully"
    assert '"segments"' in events[2]["raw"]


def test_vlm_marks_length_truncated_output_in_live_events(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    url = f"/api/assets/{asset['id']}/vlm"
    monkeypatch.setattr(vlm, "api_key", lambda: "test")

    def fake_urlopen(request, timeout):
        body = {
            "choices": [
                {
                    "finish_reason": "length",
                    "message": {"content": None, "reasoning": "still thinking..."},
                }
            ]
        }
        return io.BytesIO(json.dumps(body).encode())

    monkeypatch.setattr(vlm.urllib.request, "urlopen", fake_urlopen)
    job = wait(client, client.post(url, json={"mode": "two_stage", "garment": "G1"}).json())
    assert job["status"] == "failed"
    invalid = [e for e in job["progress"]["events"] if e["kind"] == "invalid_output"]
    assert invalid and invalid[0]["finish_reason"] == "length"
    assert "Output truncated (finish_reason=length)" in invalid[0]["error"]


def test_vlm_job_can_be_cancelled_mid_run(client, video, monkeypatch):
    import threading

    asset = client.post("/api/scan").json()["assets"][0]
    url = f"/api/assets/{asset['id']}/vlm"
    monkeypatch.setattr(vlm, "api_key", lambda: "test")

    entered = threading.Event()
    release = threading.Event()
    calls = []

    def slow_call(model, content):
        calls.append(1)
        entered.set()
        release.wait(timeout=5)
        return json.dumps({"label": "P0", "reason": "r"})

    monkeypatch.setattr(vlm, "call", slow_call)
    job = client.post(
        url, json={"mode": "slide", "garment": "G1", "step_ms": 500, "workers": 1}
    ).json()
    assert entered.wait(timeout=5)
    cancelled = client.post(f"/api/jobs/{job['id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    release.set()
    time.sleep(0.2)
    final = client.get(f"/api/jobs/{job['id']}").json()
    assert final["status"] == "cancelled"
    assert len(calls) == 1  # Remaining targets were not dispatched after cancel.
    assert client.get(url).json() == []


def test_vlm_export_phases_for_annotation_comparison(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    assert client.get("/api/vlm/export?format=csv").status_code == 400  # No runs yet.

    def fake(model, content):
        target = next(i["text"] for i in content if i.get("text", "").endswith("[TARGET]"))
        return json.dumps({"label": "P1" if target.startswith("t=1.20s") else "P0", "reason": "r"})

    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "call", fake)
    body = {"garment": "G1", "step_ms": 500, "context_ms": 1000, "workers": 1}
    job = wait(client, client.post(f"/api/assets/{asset['id']}/vlm", json=body).json())
    run_id = job["result"]["id"]
    ref = f"{asset['id']}/{run_id}"

    response = client.get("/api/vlm/export", params={"format": "json", "run": ref})
    assert response.status_code == 200
    assert f'filename="sample_{run_id}.json"' in response.headers["content-disposition"]
    value = response.json()
    assert value["kind"] == "vlm_run_export" and value["counts"]["run_count"] == 1
    record = value["records"][0]
    assert record["video_id"] == asset["path"] and record["source_hash"] == asset["hash"]
    assert record["model"] == "qwen3-vl-plus" and record["prompt_id"] == "v5"
    assert [p["phase"] for p in record["phases"]] == ["P0", "P1"]
    assert "windows" not in record

    rows = client.get("/api/vlm/export?format=csv").content.decode("utf-8-sig").splitlines()
    assert rows[0].startswith("export_schema_version,video_id,asset_id,source_hash,run_id")
    assert len(rows) == 3 and rows[2].endswith(",P1,Locate Mannequin")

    second = wait(client, client.post(f"/api/assets/{asset['id']}/vlm", json=body).json())
    response = client.get("/api/vlm/export?format=csv")
    assert response.headers["content-type"] == "application/zip"
    assert "vlm_2-runs_csv_" in response.headers["content-disposition"]
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert sorted(archive.namelist()) == sorted(
        f"sample_{r}.csv" for r in (run_id, second["result"]["id"])
    )
    assert archive.read(f"sample_{run_id}.csv").decode("utf-8-sig").count("\n") == 3

    missing = client.get("/api/vlm/export", params={"format": "csv", "run": f"{asset['id']}/x"})
    assert missing.status_code == 404


def test_provider_catalog_keeps_keys_private(monkeypatch):
    monkeypatch.setattr(vlm, "api_key", lambda: "hub-secret")
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "gateway-secret")
    options = vlm.config()["model_options"]
    gateway = next(o for o in options if o["provider"] == "vercel")
    assert gateway["id"] == "vercel:alibaba/qwen3.8-27b"
    assert gateway["model"] == "alibaba/qwen3.8-27b"
    assert gateway["configured"] is True
    assert "secret" not in json.dumps(options)


@pytest.mark.parametrize(
    "model,key,url,actual",
    [
        ("qwen3-vl-plus", "hub-secret", vlm.API_URL, "qwen3-vl-plus"),
        ("vercel:alibaba/qwen3.8-27b", "gateway-secret", vlm.GATEWAY_URL, "alibaba/qwen3.8-27b"),
    ],
)
def test_provider_request_routes(model, key, url, actual, monkeypatch):
    import io

    monkeypatch.setattr(vlm, "api_key", lambda: "hub-secret")
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "gateway-secret")
    content = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,abc"}}]

    def respond(request, timeout):
        assert request.full_url == url
        assert request.get_header("Authorization") == "Bearer " + key
        body = json.loads(request.data)
        assert body["model"] == actual
        assert body["response_format"] == {"type": "json_object"}
        assert body["messages"][0]["content"] == content
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode())

    monkeypatch.setattr(vlm.urllib.request, "urlopen", respond)
    assert vlm.call(model, content) == "ok"


def test_missing_gateway_key_does_not_fall_back(monkeypatch):
    monkeypatch.setattr(vlm, "api_key", lambda: "hub-secret")
    monkeypatch.delenv("AI_GATEWAY_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="AI_GATEWAY_API_KEY"):
        vlm.call("vercel:alibaba/qwen3.8-27b", [])
    with pytest.raises(ValueError):
        vlm.model_route("vercel:unknown")


def test_gateway_run_saves_channel_and_actual_model(client, video, monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "gateway-secret")
    monkeypatch.setattr(
        vlm, "call", lambda model, content: '{"label":"P0","reason":"Visible idle hands"}'
    )
    asset = client.post("/api/scan").json()["assets"][0]
    url = f"/api/assets/{asset['id']}/vlm"
    job = wait(
        client,
        client.post(
            url,
            json={
                "model": "vercel:alibaba/qwen3.8-27b",
                "garment": "G1",
                "workers": 1,
            },
        ).json(),
    )
    assert job["status"] == "completed", job
    run = client.get(url + "/" + job["result"]["id"]).json()
    assert run["provider"] == "vercel"
    assert run["api_url"] == vlm.GATEWAY_URL
    assert run["settings"]["model"] == "alibaba/qwen3.8-27b"
    assert client.get(url).json()[0]["provider"] == "vercel"


def test_vlm_uses_inferred_garment_and_allows_manual_override(client, video, monkeypatch):
    import shutil

    target = video.with_name("P08_04_NV_20261202_170339.mp4")
    shutil.copy(video, target)
    video.unlink()
    asset = client.post("/api/scan").json()["assets"][0]
    assert asset["study"] == {
        "participant": "P08",
        "trial": "170339",
        "garment": "G4",
        "condition": "without vision",
    }

    sent = []

    def fake(model, content):
        sent.append(content[0]["text"])
        return json.dumps({"label": "P6", "reason": "Tying front strings"})

    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "call", fake)
    url = f"/api/assets/{asset['id']}/vlm"

    # Without passing garment explicitly, VLM uses inferred G4 -> "tie-front cardigan".
    job = wait(client, client.post(url, json={"step_ms": 1000, "workers": 1}).json())
    assert job["status"] == "completed", job
    assert job["result"]["settings"]["garment"] == "G4"
    assert "tie-front cardigan" in sent[0]

    # Explicit manual override in VLM Run takes precedence over inferred G4.
    sent.clear()
    job2 = wait(
        client,
        client.post(url, json={"garment": "G5", "step_ms": 1000, "workers": 1}).json(),
    )
    assert job2["status"] == "completed", job2
    assert job2["result"]["settings"]["garment"] == "G5"
    assert "belted coat" in sent[0]


def test_delete_single_and_bulk_vlm_runs(client, video, monkeypatch):
    asset = client.post("/api/scan").json()["assets"][0]
    monkeypatch.setattr(vlm, "api_key", lambda: "test")
    monkeypatch.setattr(vlm, "call", lambda *_: json.dumps({"label": "P0", "reason": "idle"}))
    url = f"/api/assets/{asset['id']}/vlm"
    run_ids = []
    for _ in range(3):
        job = wait(client, client.post(url, json={"garment": "G1", "step_ms": 1000, "workers": 1}).json())
        assert job["status"] == "completed", job
        run_ids.append(job["result"]["id"])
    assert len(client.get("/api/vlm/runs").json()) == 3

    # Single delete
    res = client.delete(f"{url}/{run_ids[0]}")
    assert res.status_code == 200 and res.json() == {"deleted": 1}
    assert client.get(f"{url}/{run_ids[0]}").status_code == 404
    assert client.delete(f"{url}/{run_ids[0]}").status_code == 404
    assert client.delete(f"{url}/..%2F..%2Fx").status_code == 404

    # Bulk delete
    assert client.post("/api/vlm/runs/delete", json={"runs": ["badref"]}).status_code == 400
    bulk = client.post(
        "/api/vlm/runs/delete",
        json={"runs": [f"{asset['id']}/{run_ids[1]}", f"{asset['id']}/{run_ids[2]}"]},
    )
    assert bulk.status_code == 200 and bulk.json() == {"deleted": 2}
    assert client.get("/api/vlm/runs").json() == []


def test_two_stage_sampling_scales_step_and_boundary_radius_with_duration():
    assert vlm.coarse_step_ms(2000) == 200
    assert vlm.coarse_step_ms(60_000) == 1000
    assert vlm.coarse_step_ms(100_000) == 1000
    assert vlm.coarse_step_ms(150_000) == 1500
    assert vlm.coarse_step_ms(210_000) == 2100

    assert vlm.boundary_radius_ms(200) == 1200
    assert vlm.boundary_radius_ms(1000) == 1200
    assert vlm.boundary_radius_ms(1500) == 1700
    assert vlm.boundary_radius_ms(2100) == 2300
