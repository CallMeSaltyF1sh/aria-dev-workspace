"""coarse_tiles: Stage 1 global overview, then Stage 2 re-segments the timeline tile by tile.

Stage 2 of two_stage can only move each Stage 1 boundary within about 1 s. Here the timeline is
cut at the midpoint of every Stage 1 segment, so each Stage 1 boundary sits inside one tile and
the tiles cover the whole recording without overlap. Each tile is shown at about 0.5 s per frame
together with the Stage 1 draft, and the model returns the tile's segments: it may relabel, add
or remove a phase change, or move a boundary anywhere inside the tile. A tile whose answer fails
keeps the Stage 1 draft.
"""

import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import prompts
from .vlm_store import outcome
from .vlm_two_stage import (
    image_cache,
    merge_coarse,
    run_stage1,
    save_stage1_failure,
    validate_coarse,
)

MODE = "coarse_tiles"
TILE_STEP_MS = 500
TILE_MAX_MS = 20000
TILE_MIN_FRAMES = 8
TILE_MAX_FRAMES = 40
TILE_WIDTH = 640


def _grid(seconds):
    return int(round(float(seconds) * 10)) * 100


def draft_spans(coarse_segments, total_end_ms):
    """Stage 1 segments on the 0.1 s grid, contiguous over [0, total_end_ms]."""
    spans = []
    for seg in coarse_segments:
        start = (
            0 if not spans else min(max(_grid(seg["start_s"]), spans[-1][1] + 100), total_end_ms)
        )
        if spans:
            spans[-1][2] = start
        spans.append([seg["label"], start, total_end_ms])
    return [tuple(span) for span in spans if span[2] > span[1]]


def tile_spans(draft, total_end_ms):
    """Cut at the midpoint of every interior draft segment; split tiles longer than TILE_MAX_MS."""
    cuts = [0]
    for _, start, end in draft[1:-1]:
        mid = (start + end) // 200 * 100
        if cuts[-1] < mid < total_end_ms:
            cuts.append(mid)
    cuts.append(total_end_ms)
    tiles = []
    for a, b in zip(cuts, cuts[1:]):
        parts = max(1, math.ceil((b - a) / TILE_MAX_MS))
        edges = [a + (b - a) * k // parts // 100 * 100 for k in range(parts)] + [b]
        tiles += [(x, y) for x, y in zip(edges, edges[1:]) if y > x]
    return tiles


def tile_times(a, b, by_time):
    """About one frame per TILE_STEP_MS, between TILE_MIN_FRAMES and TILE_MAX_FRAMES."""
    wanted = min(TILE_MAX_FRAMES, max(TILE_MIN_FRAMES, round((b - a) / TILE_STEP_MS) + 1))
    step = max(100, (b - a) // max(1, wanted - 1) // 100 * 100)
    last = max(a, b - 100)
    times = sorted({*range(a, last + 1, step), last})
    return [t for t in times if t in by_time] or [min(by_time, key=lambda t: abs(t - a))], step


def clip(draft, a, b):
    return [(label, max(s, a), min(e, b)) for label, s, e in draft if min(e, b) > max(s, a)]


def describe(spans):
    return "\n".join(f"- {s / 1000:.1f}-{e / 1000:.1f} s: {label}" for label, s, e in spans)


def validate_tile(w0_s, w1_s):
    def validate(value):
        error = validate_coarse(value)
        if error:
            return error
        for index, segment in enumerate(value["segments"]):
            if not w0_s - 1.0 <= float(segment["start_s"]) <= w1_s:
                return (
                    f"segments.{index}.start_s: must lie within the part shown "
                    f"({w0_s:.1f}-{w1_s:.1f} s)"
                )
        return None

    return validate


def splice(segments, a, b):
    """The model's segments for tile [a, b) on the 0.1 s grid, contiguous over the tile."""
    ordered = sorted(segments, key=lambda seg: float(seg["start_s"]))
    spans = []
    for seg in ordered:
        start = a if not spans else _grid(seg["start_s"])
        if spans and not spans[-1][1] < start < b:
            continue  # Out of the tile or not after the previous start: keep the previous label.
        if spans:
            spans[-1][2] = start
        spans.append([seg["label"], start, b, seg["reason"].strip()])
    return [tuple(span) for span in spans]


def run_coarse_tiles(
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
            MODE,
            asset,
            group,
            settings,
            garment,
            prompt,
            started,
            by_time,
            save_run_fn=save_run_fn,
        )

    draft = draft_spans(merge_coarse(s1["value"]["segments"]), total_end_ms)
    draft_text = describe(draft)
    tiles = []
    for index, (a, b) in enumerate(tile_spans(draft, total_end_ms)):
        times, step = tile_times(a, b, by_time)
        for t in times:
            image(by_time[t], min(settings["width"], TILE_WIDTH))
        tiles.append({"index": index, "start_ms": a, "end_ms": b, "times_ms": times, "step": step})

    total_requests = 1 + len(tiles)
    done = 1
    lock = threading.Lock()
    progress(done, total_requests, "requesting")
    width = min(settings["width"], TILE_WIDTH)

    def refine(tile):
        nonlocal done
        check_cancel_fn(cancel_event)
        a, b = tile["start_ms"], tile["end_ms"]
        tile_draft = clip(draft, a, b)
        content = [
            {
                "type": "text",
                "text": prompts.render_tile(
                    prompt,
                    garment=garment,
                    duration_s=duration_ms / 1000,
                    draft=draft_text,
                    w0_s=a / 1000,
                    w1_s=b / 1000,
                    tile_draft=describe(tile_draft),
                    n=len(tile["times_ms"]),
                    step=tile["step"] / 1000,
                ),
            }
        ]
        for t in tile["times_ms"]:
            content += [
                {"type": "text", "text": f"t={t / 1000:.1f}s"},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/jpeg;base64," + image(by_time[t], width)},
                },
            ]

        def emit(event):
            with lock:
                report_fn(progress, done, total_requests, "requesting", event)

        status, value, raw, error, attempts = ask_fn(
            settings["model"],
            content,
            validate_tile(a / 1000, b / 1000),
            "Return only the JSON object with a non-empty segments list for the part shown.",
            label=(
                f"Tile {tile['index'] + 1}/{len(tiles)} · {a / 1000:.1f}-{b / 1000:.1f}s "
                f"({len(tile['times_ms'])} frames)"
            ),
            on_event=emit,
            reasoning=settings.get("reasoning", "off"),
            cancel_event=cancel_event,
        )
        spans = splice(value["segments"], a, b) if status == "valid" else []
        if not spans:
            spans = [(label, s, e, None) for label, s, e in tile_draft]
        with lock:
            done += 1
            progress(done, total_requests, "requesting")
        return {
            **tile,
            "status": status,
            "spans": spans,
            "draft": tile_draft,
            "error": error,
            "raw": raw,
            "attempts": attempts,
        }

    with ThreadPoolExecutor(max(1, min(settings["workers"], len(tiles)))) as pool:
        refined = list(pool.map(refine, tiles))

    windows = []
    for tile in refined:
        for k, (label, start, end, reason) in enumerate(tile["spans"]):
            target = min(start, max_grid_ms)
            windows.append(
                {
                    "start_ms": start,
                    "end_ms": end,
                    "target_ms": target,
                    "actual_target_ms": by_time[target]["actual_ms"]
                    if target in by_time
                    else float(target),
                    "context_ms": tile["times_ms"],
                    "label": label,
                    "status": tile["status"],
                    "reason": reason,
                    "error": tile["error"] if k == 0 else None,
                    "raw": tile["raw"] if k == 0 else None,
                    "attempts": tile["attempts"] if k == 0 else [],
                    # On disk only: what Stage 1 said about this tile.
                    "tile": tile["index"],
                    "draft": [list(span) for span in tile["draft"]],
                }
            )
    # On disk only: the Stage 1 answer, for Stage 1 vs Stage 2 comparisons.
    windows[0]["stage1"] = {
        "context_ms": s1["times"],
        "raw": s1["raw"],
        "attempts": s1["attempts"],
    }

    counts = {
        s: sum(item == s for item in ["valid", *[t["status"] for t in refined]])
        for s in ("valid", "invalid_output", "request_failed")
    }
    check_cancel_fn(cancel_event)
    return save_run_fn(
        asset,
        group,
        MODE,
        settings,
        garment,
        prompt,
        started,
        counts,
        outcome(counts),
        None,
        windows,
    )
