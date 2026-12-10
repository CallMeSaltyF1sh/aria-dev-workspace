"""Single-recording VLM run: sliding-window phase labels from the cached 0.1 s frames.

Ported from the DM2350 pilot (`run_vlm.py --mode slide`). Each target cell is labelled by one
independent request that carries the target frame plus context frames on both sides.
"""

import base64
import io
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Literal

from dotenv import load_dotenv
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import frame_sets, prompts
from .storage import LOCK, ROOT, WORK, atomic_json, read_json

# .env.local wins over the shell, so the project key is used even if one is exported.
load_dotenv(ROOT / ".env.local", override=True)
API_URL = os.environ.get("VLM_API_URL", "https://aihubmix.com/v1/chat/completions")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
GATEWAY_URL = "https://ai-gateway.vercel.sh/v1/chat/completions"
GATEWAY_MODELS = ("alibaba/qwen3.8-27b",)
LABELS = prompts.LABELS
FRAME_CACHE_WIDTH = 1280  # Same cache the Frames & QC tab generates.
COARSE_MAX_FRAMES = 60
BOUNDARY_RADIUS_MS = 1200


class Answer(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    label: Literal["P0", "P1", "P2", "P3", "P4", "P5", "P6", "unclear"]
    reason: str = Field(min_length=1, max_length=2000)


class CoarseItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Literal["P0", "P1", "P2", "P3", "P4", "P5", "P6", "unclear"]
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)
    reason: str = Field(min_length=1, max_length=2000)


class CoarseAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    segments: list[CoarseItem] = Field(min_length=1, max_length=200)


class BoundaryAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transition_s: float = Field(ge=0)
    reason: str = Field(min_length=1, max_length=2000)


def api_key():
    return os.environ.get("AIHUBMIX_API_KEY", "")


def openrouter_key():
    return os.environ.get("OPENROUTER_API_KEY", "")


def listed(name):
    return [m.strip() for m in os.environ.get(name, "").split(",") if m.strip()]


def models():
    """Models offered in the UI: `VLM_MODELS` (AIHubMix), `OPENROUTER_MODELS`, then
    `SELF_HOSTED_MODELS` in .env.local, comma-separated, first is default.

    Keep each list in line with its key's model scope in the provider console; the API does
    not report that scope.
    """
    return list(
        dict.fromkeys(
            listed("VLM_MODELS") + listed("OPENROUTER_MODELS") + listed("SELF_HOSTED_MODELS")
        )
    ) or ["qwen3-vl-plus"]


def model_route(model):
    """Provider serving `model`: Vercel for `vercel:` ids, a self-hosted vLLM server (no key)
    for `SELF_HOSTED_MODELS`, OpenRouter for models only in `OPENROUTER_MODELS`, else AIHubMix.
    `reasoning`: whether the provider honours the Reasoning setting."""
    if model.startswith("vercel:"):
        slug = model.removeprefix("vercel:")
        if slug not in GATEWAY_MODELS:
            raise ValueError("Model is not in the Vercel AI Gateway model list.")
        return {
            "provider": "vercel",
            "provider_name": "Vercel AI Gateway",
            "model": slug,
            "api_url": GATEWAY_URL,
            "key_env": "AI_GATEWAY_API_KEY",
            "reasoning": False,
        }
    if model not in models():
        raise ValueError(
            "Model is not in VLM_MODELS, OPENROUTER_MODELS or SELF_HOSTED_MODELS. "
            "Add it to .env.local and restart."
        )
    if model in listed("SELF_HOSTED_MODELS"):
        return {
            "provider": "self_hosted",
            "provider_name": "Self-hosted vLLM",
            "model": model,
            "api_url": os.environ.get("SELF_HOSTED_API_URL", ""),
            "key_env": "SELF_HOSTED_API_URL",
            "reasoning": True,
        }
    if model in listed("OPENROUTER_MODELS") and model not in listed("VLM_MODELS"):
        return {
            "provider": "openrouter",
            "provider_name": "OpenRouter",
            "model": model,
            "api_url": OPENROUTER_URL,
            "key_env": "OPENROUTER_API_KEY",
            "reasoning": True,
        }
    return {
        "provider": "aihubmix",
        "provider_name": "AIHubMix",
        "model": model,
        "api_url": API_URL,
        "key_env": "AIHUBMIX_API_KEY",
        "reasoning": False,
    }


def route_key(route):
    return {
        "aihubmix": api_key,
        "openrouter": openrouter_key,
        "vercel": lambda: os.environ.get("AI_GATEWAY_API_KEY", ""),
    }.get(route["provider"], lambda: "")()


def route_ready(route):
    """The self-hosted server needs only its URL; every other provider needs its key."""
    return bool(route["api_url"] if route["provider"] == "self_hosted" else route_key(route))


def require_route(model):
    route = model_route(model)
    if not route_ready(route):
        raise ValueError(f"{route['key_env']} is not set. Add it to .env.local and restart.")
    return route


def model_options():
    options = []
    for model in [*models(), *("vercel:" + slug for slug in GATEWAY_MODELS)]:
        route = model_route(model)
        options.append({"id": model, **route, "configured": route_ready(route)})
    return options


def config():
    options = model_options()
    return {
        "configured": any(option["configured"] for option in options),
        "api_url": API_URL,
        "models": models(),
        "model_options": options,
    }


_TRACE = threading.local()
MAX_EVENT_RAW = 4000
MAX_EVENT_REASONING = 1000


class CancelledError(Exception):
    pass


def _check_cancel(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("Cancelled by user.")


def _sleep(seconds, cancel_event=None):
    if cancel_event is not None:
        if cancel_event.wait(seconds):
            raise CancelledError("Cancelled by user.")
    else:
        time.sleep(seconds)


def _clip(text, limit):
    if not isinstance(text, str) or len(text) <= limit:
        return text
    return text[:limit] + f"\n… ({len(text) - limit} more chars)"


def _extract_usage(payload):
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return None
    out = {}
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        if isinstance(usage.get(key), int):
            out[key] = usage[key]
    details = usage.get("completion_tokens_details")
    if isinstance(details, dict) and isinstance(details.get("reasoning_tokens"), int):
        out["reasoning_tokens"] = details["reasoning_tokens"]
    return out or None


def _extract_reasoning(message):
    if not isinstance(message, dict):
        return None
    for key in ("reasoning", "reasoning_content"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


REASONING_MAX_TOKENS = {"low": 8192, "medium": 16384}


def _reasoning_payload(reasoning):
    if reasoning in (False, None, "", "off"):
        return {"enabled": False}, None
    effort = reasoning if reasoning in REASONING_MAX_TOKENS else "low"
    return {"effort": effort}, REASONING_MAX_TOKENS[effort]


def call(model, content, retries=3, reasoning="off"):
    """Return the model's text, or raise after `retries` failed requests."""
    try:
        route = require_route(model)
    except ValueError as failure:
        raise RuntimeError(str(failure)) from failure
    key = route_key(route)
    body = {
        "model": route["model"],
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": content}],
    }
    reasoning_cfg, max_tokens = _reasoning_payload(reasoning)
    if route["provider"] == "openrouter":
        body["reasoning"] = reasoning_cfg
    elif route["provider"] == "self_hosted":
        # vLLM has no effort setting: the Qwen chat template switches thinking on or off and
        # the effort only sets the token budget.
        body["chat_template_kwargs"] = {"enable_thinking": max_tokens is not None}
        # Some vLLM builds' JSON-constrained decoding derails Qwen3.5 on long multi-image
        # prompts (repeated segments, boundaries copied unchanged). Answers are still parsed,
        # validated and retried as JSON below.
        del body["response_format"]
    else:
        max_tokens = None
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
        # Thinking models loop under greedy decoding (temperature=0).
        body["temperature"] = 0.6
        body["top_p"] = 0.95
    request = urllib.request.Request(
        route["api_url"],
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    trace = getattr(_TRACE, "current", None)
    cancel_event = trace.get("cancel_event") if trace is not None else None
    error = None
    for attempt in range(retries):
        _check_cancel(cancel_event)
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                payload = json.load(response)
                choice = payload["choices"][0]
                message = choice["message"]
                if trace is not None:
                    trace["usage"] = _extract_usage(payload)
                    trace["reasoning"] = _extract_reasoning(message)
                    trace["finish_reason"] = choice.get("finish_reason")
                return message["content"]
        except CancelledError:
            raise
        except urllib.error.HTTPError as failure:
            # Keep the provider's message, never the request headers.
            detail = failure.read().decode(errors="replace")
            if key:
                detail = detail.replace(key, "[redacted]")
            error = f"HTTP {failure.code}: {detail[:300]}"
            if failure.code in {400, 401, 403, 404}:
                break
        except Exception as failure:
            error = str(failure)
        if attempt < retries - 1:
            delay = 3 * (attempt + 1)
            if trace is not None and trace.get("on_retry"):
                trace["on_retry"](attempt + 1, retries, error, delay)
            _sleep(delay, cancel_event)
    raise RuntimeError(error)


def parse(text):
    if not isinstance(text, str):
        return None
    match = re.search(r"\{.*\}", text or "", re.S)
    try:
        return json.loads(match.group(0)) if match else None
    except json.JSONDecodeError:
        return None


def validate(value):
    try:
        answer = Answer.model_validate(value)
    except ValidationError as failure:
        error = failure.errors(include_input=False, include_url=False)[0]
        return f"{'.'.join(map(str, error['loc'])) or 'answer'}: {error['msg']}"
    if not answer.reason.strip():
        return "reason must not be blank"
    return None


def validate_coarse(value):
    try:
        answer = CoarseAnswer.model_validate(value)
    except ValidationError as failure:
        error = failure.errors(include_input=False, include_url=False)[0]
        return f"{'.'.join(map(str, error['loc'])) or 'segments'}: {error['msg']}"
    for index, segment in enumerate(answer.segments):
        if not segment.reason.strip():
            return f"segments.{index}.reason: reason must not be blank"
        if segment.end_s <= segment.start_s:
            return f"segments.{index}.end_s: must be greater than start_s"
    return None


def validate_boundary(value):
    try:
        answer = BoundaryAnswer.model_validate(value)
    except ValidationError as failure:
        error = failure.errors(include_input=False, include_url=False)[0]
        return f"{'.'.join(map(str, error['loc'])) or 'answer'}: {error['msg']}"
    if not answer.reason.strip():
        return "reason must not be blank"
    return None


def _make_event(label, kind, **fields):
    event = {"at": datetime.now(UTC).isoformat(), "label": label, "kind": kind}
    for key, value in fields.items():
        if value is not None:
            event[key] = value
    return event


def _report(progress, completed, total, stage, event=None):
    if event is None:
        progress(completed, total, stage)
    else:
        progress(completed, total, stage, event)


def ask(
    model,
    content,
    validator,
    hint,
    label=None,
    on_event=None,
    reasoning="off",
    cancel_event=None,
):
    raw, value, error = None, None, None
    attempts = []
    request_content = content
    use_reasoning = reasoning not in (False, None, "", "off")
    for turn in range(2):
        _check_cancel(cancel_event)
        if on_event and label:
            on_event(
                _make_event(
                    label,
                    "start" if turn == 0 else "retry",
                    attempt=turn + 1,
                )
            )
        t0 = time.monotonic()
        trace = {"cancel_event": cancel_event}
        if on_event and label:
            trace["on_retry"] = lambda try_num, max_tries, err, delay: on_event(
                _make_event(
                    label,
                    "retry",
                    attempt=turn + 1,
                    elapsed_s=round(time.monotonic() - t0, 1),
                    error=f"HTTP attempt {try_num}/{max_tries} failed ({err}); retrying in {delay}s",
                )
            )
        _TRACE.current = trace
        try:
            reply = (
                call(model, request_content, reasoning=reasoning)
                if use_reasoning
                else call(model, request_content)
            )
            _check_cancel(cancel_event)
            raw = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
            value = parse(reply)
            error = validator(value)
            status = "invalid_output" if error else "valid"
            if status == "invalid_output" and trace.get("finish_reason") == "length":
                error = f"Output truncated (finish_reason=length): {error}"
        except RuntimeError as failure:
            raw, status, error = None, "request_failed", str(failure)
        finally:
            _TRACE.current = None
        elapsed = round(time.monotonic() - t0, 1)
        attempts.append({"status": status, "raw": raw, "error": error})
        if on_event and label:
            on_event(
                _make_event(
                    label,
                    status,
                    attempt=turn + 1,
                    elapsed_s=elapsed,
                    raw=_clip(raw, MAX_EVENT_RAW),
                    reasoning=_clip(trace.get("reasoning"), MAX_EVENT_REASONING),
                    usage=trace.get("usage"),
                    finish_reason=trace.get("finish_reason"),
                    error=error,
                )
            )
        if status != "invalid_output":
            break
        reminder = f"Your previous answer was invalid: {error}. {hint}"
        request_content = content + [{"type": "text", "text": reminder}]
    return status, value, raw, error, attempts


def encode(path, width):
    with Image.open(path) as image:
        image.thumbnail((width, width * 4))
        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, "JPEG", quality=85)
    return base64.b64encode(buffer.getvalue()).decode()


def targets(duration_ms, step_ms, context_ms):
    """One target per step-long cell, at the 0.1 s grid point nearest the cell centre
    (ties round up)."""
    cells, k = [], context_ms // step_ms
    for start in range(0, int(duration_ms), step_ms):
        end = min(start + step_ms, int(duration_ms))
        target = min((start + end + 100) // 200 * 100, (int(duration_ms) - 1) // 100 * 100)
        context = [target + j * step_ms for j in range(-k, k + 1)]
        cells.append(
            {
                "start_ms": start,
                "end_ms": end,
                "target_ms": target,
                "context_ms": [t for t in context if 0 <= t < duration_ms],
            }
        )
    return cells


def coarse_step_ms(duration_ms):
    if duration_ms <= 3000:
        return 200
    return max(1000, math.ceil(duration_ms / COARSE_MAX_FRAMES / 100) * 100)


def merge(windows):
    segments = []
    for window in windows:
        if segments and segments[-1]["label"] == window["label"]:
            segments[-1]["end_ms"] = window["end_ms"]
        else:
            segments.append(
                {
                    "label": window["label"],
                    "start_ms": window["start_ms"],
                    "end_ms": window["end_ms"],
                }
            )
    return segments


def save_run(
    asset, group, mode, settings, garment, prompt, started, counts, status, error, windows
):
    route = model_route(settings["model"])
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    result = {
        "id": run_id,
        "asset_id": asset["id"],
        "source_hash": asset["hash"],
        "frame_set_id": group["id"],
        "created_at": datetime.now(UTC).isoformat(),
        "mode": mode,
        "api_url": route["api_url"],
        "provider": route["provider"],
        "settings": {
            **settings,
            "model": route["model"],
            "provider": route["provider"],
            "garment": garment,
        },
        "prompt_id": prompt["id"],
        "prompt_hash": prompt["hash"],
        # The wording itself, so the run stays readable even if prompts/ changes.
        "prompt": {key: prompt[key] for key in ("name", *prompts.EDITABLE)},
        "seconds": round(time.time() - started, 1),
        "counts": counts,
        "status": status,
        "error": error,
        "windows": windows,
        "phases": merge(windows),
    }
    atomic_json(WORK / "vlm" / asset["id"] / f"{run_id}.json", result)
    return summary(result)


def run_two_stage(
    asset, group, folder, by_time, settings, garment, prompt, progress, cancel_event=None
):
    started = time.time()
    _check_cancel(cancel_event)
    duration_ms = group["duration_ms"]
    total_end_ms = max(100, int(duration_ms))
    max_grid_ms = max(by_time)
    step_ms = coarse_step_ms(duration_ms)
    coarse_times = [t for t in range(0, int(duration_ms), step_ms) if t in by_time] or [0]

    images = {}

    def image(frame, width):
        key = (frame["file"], width)
        if key not in images:
            images[key] = encode(folder / frame["file"], width)
        return images[key]

    coarse_width = min(settings["width"], 512)
    for t in coarse_times:
        image(by_time[t], coarse_width)

    progress(0, 1, "coarse")
    s1_content = [
        {
            "type": "text",
            "text": prompts.render_coarse(
                prompt,
                garment=garment,
                duration_s=duration_ms / 1000,
                n=len(coarse_times),
                step=step_ms / 1000,
            ),
        }
    ]
    for t in coarse_times:
        frame = by_time[t]
        s1_content += [
            {"type": "text", "text": f"t={t / 1000:.1f}s"},
            {
                "type": "image_url",
                "image_url": {"url": "data:image/jpeg;base64," + image(frame, coarse_width)},
            },
        ]

    reasoning = settings.get("reasoning", "off")
    s1_label = f"Stage 1 · coarse ({len(coarse_times)} frames)"
    s1_status, s1_value, s1_raw, s1_error, s1_attempts = ask(
        settings["model"],
        s1_content,
        validate_coarse,
        "Return only the JSON object with a non-empty segments list.",
        label=s1_label,
        on_event=lambda event: _report(progress, 0, 1, "coarse", event),
        reasoning=reasoning,
        cancel_event=cancel_event,
    )
    _check_cancel(cancel_event)
    if s1_status != "valid":
        counts = {s: int(s == s1_status) for s in ("valid", "invalid_output", "request_failed")}
        window = {
            "start_ms": 0,
            "end_ms": total_end_ms,
            "target_ms": 0,
            "actual_target_ms": by_time[0]["actual_ms"],
            "context_ms": coarse_times,
            "label": s1_status,
            "status": s1_status,
            "reason": None,
            "error": s1_error,
            "raw": s1_raw,
            "attempts": s1_attempts,
        }
        return save_run(
            asset,
            group,
            "two_stage",
            settings,
            garment,
            prompt,
            started,
            counts,
            "failed",
            f"Stage 1 global segmentation failed: {s1_error}",
            [window],
        )

    # Collapse adjacent coarse segments that carry the same label before boundary refinement.
    coarse_segments = []
    for item in s1_value["segments"]:
        entry = {
            "label": item["label"],
            "start_s": float(item["start_s"]),
            "end_s": float(item["end_s"]),
            "reason": item["reason"].strip(),
        }
        if coarse_segments and coarse_segments[-1]["label"] == entry["label"]:
            coarse_segments[-1]["end_s"] = entry["end_s"]
        else:
            coarse_segments.append(entry)

    boundaries = []
    for index in range(len(coarse_segments) - 1):
        left, right = coarse_segments[index], coarse_segments[index + 1]
        approx_ms = min(
            max(100, round(left["end_s"] * 10) * 100),
            max(100, max_grid_ms),
        )
        w0 = max(0, approx_ms - BOUNDARY_RADIUS_MS)
        w1 = min(max_grid_ms, approx_ms + BOUNDARY_RADIUS_MS)
        times_ms = [t for t in range(w0, w1 + 1, 100) if t in by_time] or [approx_ms]
        for t in times_ms:
            image(by_time[t], settings["width"])
        boundaries.append(
            {
                "index": index,
                "from_label": left["label"],
                "to_label": right["label"],
                "approx_ms": approx_ms,
                "times_ms": times_ms,
            }
        )

    total_requests = 1 + len(boundaries)
    done = 1
    lock = threading.Lock()
    progress(done, total_requests, "requesting")

    def refine_one(boundary):
        nonlocal done
        _check_cancel(cancel_event)
        times_ms = boundary["times_ms"]
        content = [
            {
                "type": "text",
                "text": prompts.render_boundary(
                    prompt,
                    garment=garment,
                    from_label=boundary["from_label"],
                    to_label=boundary["to_label"],
                    approx_s=boundary["approx_ms"] / 1000,
                    w0_s=times_ms[0] / 1000,
                    w1_s=times_ms[-1] / 1000,
                    n=len(times_ms),
                ),
            }
        ]
        for t in times_ms:
            frame = by_time[t]
            content += [
                {"type": "text", "text": f"t={t / 1000:.1f}s"},
                {
                    "type": "image_url",
                    "image_url": {
                        "url": "data:image/jpeg;base64," + image(frame, settings["width"])
                    },
                },
            ]
        b_label = (
            f"Boundary {boundary['index'] + 1}/{len(boundaries)} · "
            f"{boundary['from_label']}→{boundary['to_label']} "
            f"(~{boundary['approx_ms'] / 1000:.1f}s, {len(times_ms)} frames)"
        )

        def emit_boundary(event):
            with lock:
                _report(progress, done, total_requests, "requesting", event)

        status, value, raw, error, attempts = ask(
            settings["model"],
            content,
            validate_boundary,
            "Return only the JSON object with transition_s and a non-empty string reason.",
            label=b_label,
            on_event=emit_boundary,
            reasoning=reasoning,
            cancel_event=cancel_event,
        )
        if status == "valid":
            snapped = round(float(value["transition_s"]) * 10) * 100
            refined_ms = max(times_ms[0], min(times_ms[-1], snapped))
            reason = value["reason"].strip()
        else:
            refined_ms = boundary["approx_ms"]
            reason = None
        with lock:
            done += 1
            progress(done, total_requests, "requesting")
        return {
            **boundary,
            "status": status,
            "refined_ms": refined_ms,
            "reason": reason,
            "error": error,
            "raw": raw,
            "attempts": attempts,
        }

    refined = []
    if boundaries:
        with ThreadPoolExecutor(min(settings["workers"], len(boundaries))) as pool:
            refined = list(pool.map(refine_one, boundaries))

    request_statuses = ["valid", *[b["status"] for b in refined]]
    counts = {
        s: sum(item == s for item in request_statuses)
        for s in ("valid", "invalid_output", "request_failed")
    }
    status = outcome(counts)

    windows = []
    cursor_ms = 0
    count_seg = len(coarse_segments)
    for i, seg in enumerate(coarse_segments):
        if i < len(refined):
            remaining = count_seg - 1 - i
            upper = max(cursor_ms + 100, total_end_ms - 100 * remaining)
            end_ms = min(upper, max(cursor_ms + 100, refined[i]["refined_ms"]))
            end_ms = min(end_ms, total_end_ms)
        else:
            end_ms = max(cursor_ms + 1, total_end_ms)

        target_ms = min(max(0, (cursor_ms // 100) * 100), max_grid_ms)
        if i == 0:
            win_status = "valid"
            reason = seg["reason"]
            error = None
            raw = s1_raw
            attempts = s1_attempts
            ctx = coarse_times
        else:
            incoming = refined[i - 1]
            win_status = incoming["status"]
            reason = (
                f"{incoming['reason']} · {seg['reason']}" if incoming["reason"] else seg["reason"]
            )
            error = incoming["error"]
            raw = incoming["raw"]
            attempts = incoming["attempts"]
            ctx = incoming["times_ms"]

        windows.append(
            {
                "start_ms": cursor_ms,
                "end_ms": end_ms,
                "target_ms": target_ms,
                "actual_target_ms": by_time[target_ms]["actual_ms"],
                "context_ms": ctx,
                "label": seg["label"],
                "status": win_status,
                "reason": reason,
                "error": error,
                "raw": raw,
                "attempts": attempts,
            }
        )
        cursor_ms = end_ms

    _check_cancel(cancel_event)
    return save_run(
        asset,
        group,
        "two_stage",
        settings,
        garment,
        prompt,
        started,
        counts,
        status,
        None,
        windows,
    )


def run(asset, settings, progress=lambda *_: None, cancel_event=None):
    _check_cancel(cancel_event)
    require_route(settings["model"])
    garment = settings["garment"] or asset["study"].get("garment")
    if garment not in prompts.GARMENT_PROMPTS:
        raise ValueError("Choose the garment (G1-G5), or set it in Metadata.")
    prompt = prompts.get(settings["prompt_id"])
    group = frame_sets.generate(asset, {"width": FRAME_CACHE_WIDTH}, progress)
    _check_cancel(cancel_event)
    folder = WORK / "frames" / asset["id"] / group["id"]
    by_time = {t: frame for frame in group["frames"] for t in frame["requested_times_ms"]}
    if settings.get("mode", "slide") == "two_stage":
        return run_two_stage(
            asset, group, folder, by_time, settings, garment, prompt, progress, cancel_event
        )
    cells = targets(group["duration_ms"], settings["step_ms"], settings["context_ms"])
    images = {}

    def image(frame):
        if frame["file"] not in images:
            images[frame["file"]] = encode(folder / frame["file"], settings["width"])
        return images[frame["file"]]

    done = 0
    lock = threading.Lock()
    started = time.time()

    def one(item):
        index, cell = item
        nonlocal done
        _check_cancel(cancel_event)
        frames = [by_time[t] for t in cell["context_ms"]]
        target = by_time[cell["target_ms"]]
        content = [
            {
                "type": "text",
                "text": prompts.render(
                    prompt,
                    garment=garment,
                    n=len(frames),
                    step=settings["step_ms"] / 1000,
                    target=target["actual_ms"] / 1000,
                ),
            }
        ]
        for frame in frames:
            tag = " [TARGET]" if frame is target else ""
            content += [
                {"type": "text", "text": f"t={frame['actual_ms'] / 1000:.2f}s{tag}"},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/jpeg;base64," + image(frame)},
                },
            ]
        t_label = f"Target {index + 1}/{len(cells)} · t={target['actual_ms'] / 1000:.2f}s"

        def emit_target(event):
            with lock:
                _report(progress, done, len(cells), "requesting", event)

        status, value, raw, error, attempts = ask(
            settings["model"],
            content,
            validate,
            "Return only the JSON object with label and a non-empty string reason.",
            label=t_label,
            on_event=emit_target,
            reasoning=settings.get("reasoning", "off"),
            cancel_event=cancel_event,
        )
        with lock:
            done += 1
            progress(done, len(cells), "requesting")
        return {
            **cell,
            "actual_target_ms": target["actual_ms"],
            "label": value["label"] if status == "valid" else status,
            "status": status,
            "reason": value["reason"] if status == "valid" else None,
            "error": error,
            "raw": raw,
            "attempts": attempts,
        }

    progress(0, len(cells), "requesting")
    # Encode once up front so worker threads only read the shared cache.
    for cell in cells:
        for t in cell["context_ms"]:
            image(by_time[t])
    with ThreadPoolExecutor(settings["workers"]) as pool:
        windows = list(pool.map(one, enumerate(cells)))
    counts = {
        status: sum(w["status"] == status for w in windows)
        for status in ("valid", "invalid_output", "request_failed")
    }
    status = outcome(counts)
    error = None
    if status == "failed":
        first = next((w["error"] for w in windows if w["error"]), "No valid response.")
        error = f"No valid predictions from {len(windows)} targets: {first}"
    _check_cancel(cancel_event)
    return save_run(
        asset,
        group,
        "slide",
        settings,
        garment,
        prompt,
        started,
        counts,
        status,
        error,
        windows,
    )


def summary(value):
    return {key: value[key] for key in ("id", "created_at", "settings", "counts")} | {
        "seconds": value.get("seconds"),
        "mode": value.get("mode", value.get("settings", {}).get("mode", "slide")),
        "status": value.get("status", outcome(value["counts"])),
        "error": value.get("error"),
        "provider": value.get("provider") or saved_provider(value.get("api_url", "")),
    }


def saved_provider(api_url):
    """Provider of a run saved before runs recorded it, from the endpoint it called."""
    if api_url == GATEWAY_URL:
        return "vercel"
    if api_url == OPENROUTER_URL:
        return "openrouter"
    if not api_url or api_url == API_URL or "aihubmix.com" in api_url:
        return "aihubmix"
    return "self_hosted"


def outcome(counts):
    if not counts.get("valid", 0):
        return "failed"
    if counts.get("invalid_output", 0) or counts.get("request_failed", 0):
        return "partially_completed"
    return "completed"


def runs(asset_id):
    folder = WORK / "vlm" / asset_id
    values = [summary(read_json(path)) for path in folder.glob("*.json")]
    return sorted(values, key=lambda value: value["created_at"], reverse=True)


def all_runs(assets):
    """Every saved run across recordings, newest first."""
    values = []
    for asset in assets:
        for path in (WORK / "vlm" / asset["id"]).glob("*.json"):
            run = read_json(path)
            values.append(
                summary(run)
                | {
                    "asset_id": asset["id"],
                    "video_id": asset["path"],
                    # Runs saved before prompt versions all used v1's wording.
                    "prompt_id": run.get("prompt_id", "v1"),
                    "prompt_hash": run["prompt_hash"],
                }
            )
    return sorted(values, key=lambda value: value["created_at"], reverse=True)


def run_path(asset_id, run_id):
    if not re.fullmatch(r"[0-9TZ]{16}-[a-f0-9]{6}", run_id):
        raise FileNotFoundError("VLM run not found.")
    try:
        if str(uuid.UUID(asset_id)) != asset_id:
            raise ValueError
    except ValueError:
        raise FileNotFoundError("VLM run not found.") from None
    return WORK / "vlm" / asset_id / f"{run_id}.json"


def get(asset_id, run_id):
    path = run_path(asset_id, run_id)
    if not path.exists():
        raise FileNotFoundError("VLM run not found.")
    value = read_json(path)
    return value | summary(value)


def delete(asset_id, run_id):
    with LOCK:
        path = run_path(asset_id, run_id)
        if not path.exists():
            raise FileNotFoundError("VLM run not found.")
        path.unlink()


def delete_runs(refs):
    """Delete one or more saved runs specified as '<asset_id>/<run_id>'."""
    targets = []
    seen = set()
    for ref in refs:
        parts = ref.split("/")
        if len(parts) != 2:
            raise ValueError(f"Invalid run reference: {ref}")
        key = (parts[0], parts[1])
        if key in seen:
            continue
        seen.add(key)
        targets.append(run_path(*key))
    with LOCK:
        missing = [p for p in targets if not p.exists()]
        if missing:
            raise FileNotFoundError("VLM run not found.")
        for path in targets:
            path.unlink()
    return len(targets)
