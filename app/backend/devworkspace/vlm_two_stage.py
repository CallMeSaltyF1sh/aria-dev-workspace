"""Two-stage VLM segmentation: global coarse overview followed by 0.1 s boundary refinement."""

import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import prompts
from .vlm_store import outcome

COARSE_MAX_FRAMES = 100
COARSE_MAX_WIDTH = 640
BOUNDARY_RADIUS_MS = 1200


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


def coarse_step_ms(duration_ms):
    if duration_ms <= 3000:
        return 200
    return max(1000, math.ceil(duration_ms / COARSE_MAX_FRAMES / 100) * 100)


def boundary_radius_ms(step_ms):
    """Cover at least one full Stage 1 step plus margin so true transitions stay in view."""
    return max(BOUNDARY_RADIUS_MS, step_ms + 200)


def image_cache(folder, encode_fn):
    """Encode each (frame, width) once per run."""
    images = {}

    def image(frame, width):
        key = (frame["file"], width)
        if key not in images:
            images[key] = encode_fn(folder / frame["file"], width)
        return images[key]

    return image


def run_stage1(
    group, by_time, settings, garment, prompt, progress, cancel_event, image, *, ask_fn, report_fn
):
    """Stage 1: one request over evenly spaced frames that segments the whole recording."""
    duration_ms = group["duration_ms"]
    step_ms = coarse_step_ms(duration_ms)
    coarse_times = [t for t in range(0, int(duration_ms), step_ms) if t in by_time] or [0]
    coarse_width = min(settings["width"], COARSE_MAX_WIDTH)
    for t in coarse_times:
        image(by_time[t], coarse_width)

    progress(0, 1, "coarse")
    content = [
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
        content += [
            {"type": "text", "text": f"t={t / 1000:.1f}s"},
            {
                "type": "image_url",
                "image_url": {"url": "data:image/jpeg;base64," + image(frame, coarse_width)},
            },
        ]

    status, value, raw, error, attempts = ask_fn(
        settings["model"],
        content,
        validate_coarse,
        "Return only the JSON object with a non-empty segments list.",
        label=f"Stage 1 · coarse ({len(coarse_times)} frames)",
        on_event=lambda event: report_fn(progress, 0, 1, "coarse", event),
        reasoning=settings.get("reasoning", "off"),
        cancel_event=cancel_event,
    )
    return {
        "step_ms": step_ms,
        "times": coarse_times,
        "status": status,
        "value": value,
        "raw": raw,
        "error": error,
        "attempts": attempts,
    }


def save_stage1_failure(
    s1, mode, asset, group, settings, garment, prompt, started, by_time, *, save_run_fn
):
    status = s1["status"]
    counts = {s: int(s == status) for s in ("valid", "invalid_output", "request_failed")}
    window = {
        "start_ms": 0,
        "end_ms": max(100, int(group["duration_ms"])),
        "target_ms": 0,
        "actual_target_ms": by_time[0]["actual_ms"],
        "context_ms": s1["times"],
        "label": status,
        "status": status,
        "reason": None,
        "error": s1["error"],
        "raw": s1["raw"],
        "attempts": s1["attempts"],
    }
    return save_run_fn(
        asset,
        group,
        mode,
        settings,
        garment,
        prompt,
        started,
        counts,
        "failed",
        f"Stage 1 global segmentation failed: {s1['error']}",
        [window],
    )


def merge_coarse(segments):
    """Collapse adjacent Stage 1 segments that carry the same label."""
    merged = []
    for item in segments:
        entry = {
            "label": item["label"],
            "start_s": float(item["start_s"]),
            "end_s": float(item["end_s"]),
            "reason": item["reason"].strip(),
        }
        if merged and merged[-1]["label"] == entry["label"]:
            merged[-1]["end_s"] = entry["end_s"]
        else:
            merged.append(entry)
    return merged


def run_two_stage(
    asset,
    group,
    folder,
    by_time,
    settings,
    garment,
    prompt,
    progress,
    cancel_event=None,
    *,
    ask_fn,
    encode_fn,
    check_cancel_fn,
    report_fn,
    save_run_fn,
):
    started = time.time()
    check_cancel_fn(cancel_event)
    duration_ms = group["duration_ms"]
    total_end_ms = max(100, int(duration_ms))
    max_grid_ms = max(by_time)
    image = image_cache(folder, encode_fn)
    reasoning = settings.get("reasoning", "off")
    s1 = run_stage1(
        group,
        by_time,
        settings,
        garment,
        prompt,
        progress,
        cancel_event,
        image,
        ask_fn=ask_fn,
        report_fn=report_fn,
    )
    check_cancel_fn(cancel_event)
    if s1["status"] != "valid":
        return save_stage1_failure(
            s1,
            "two_stage",
            asset,
            group,
            settings,
            garment,
            prompt,
            started,
            by_time,
            save_run_fn=save_run_fn,
        )
    step_ms = s1["step_ms"]
    coarse_times = s1["times"]
    s1_raw, s1_attempts = s1["raw"], s1["attempts"]
    coarse_segments = merge_coarse(s1["value"]["segments"])

    radius_ms = boundary_radius_ms(step_ms)
    boundaries = []
    for index in range(len(coarse_segments) - 1):
        left, right = coarse_segments[index], coarse_segments[index + 1]
        approx_ms = min(
            max(100, round(left["end_s"] * 10) * 100),
            max(100, max_grid_ms),
        )
        w0 = max(0, approx_ms - radius_ms)
        w1 = min(max_grid_ms, approx_ms + radius_ms)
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
        check_cancel_fn(cancel_event)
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
                report_fn(progress, done, total_requests, "requesting", event)

        status, value, raw, error, attempts = ask_fn(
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

    check_cancel_fn(cancel_event)
    return save_run_fn(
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
