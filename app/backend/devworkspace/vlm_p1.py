"""coarse_p1: Stage 1 global overview, then Stage 2 only adds missed P1 (locating the mannequin).

On Dev68, re-segmenting every part of the timeline (coarse_tiles) fixed about as many frames as it
broke, mostly by flipping P5/P6, while denser frames clearly helped short P1. Here Stage 2 only
searches for P1 before the wearer starts placing the garment (the first P4, P5 or P6 of the draft,
plus a margin), at about 0.5 s per frame. P1 found there replaces draft P0, P2 or P3 frames;
every other label and boundary of Stage 1 is kept, except that a Stage 1 P0 between two dressing
phases takes the phase before it (see fill_mid_p0).
"""

import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import prompts
from .vlm_store import outcome
from .vlm_tiles import TILE_MAX_MS, TILE_WIDTH, _grid, clip, describe, draft_spans, tile_times
from .vlm_two_stage import image_cache, merge_coarse, run_stage1, save_stage1_failure

MODE = "coarse_p1"
SEARCH_MARGIN_MS = 2000
PLACING = ("P4", "P5", "P6")
REPLACEABLE = ("P0", "P1", "P2", "P3")
DRESSING = ("P1", "P2", "P3", "P4", "P5", "P6")


class P1Item(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)
    reason: str = Field(min_length=1, max_length=2000)


class P1Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    p1: list[P1Item] = Field(max_length=50)


def validate_p1(w0_s, w1_s):
    def validate(value):
        try:
            answer = P1Answer.model_validate(value)
        except ValidationError as failure:
            error = failure.errors(include_input=False, include_url=False)[0]
            return f"{'.'.join(map(str, error['loc'])) or 'p1'}: {error['msg']}"
        for index, item in enumerate(answer.p1):
            if not item.reason.strip():
                return f"p1.{index}.reason: reason must not be blank"
            if item.end_s <= item.start_s:
                return f"p1.{index}.end_s: must be greater than start_s"
            if item.start_s < w0_s - 1.0 or item.end_s > w1_s + 1.0:
                return f"p1.{index}: must lie within the part shown ({w0_s:.1f}-{w1_s:.1f} s)"
        return None

    return validate


def search_tiles(draft, total_end_ms):
    """[0, first placing phase + margin), split into tiles of at most TILE_MAX_MS."""
    first = next((start for label, start, _ in draft if label in PLACING), total_end_ms)
    end = min(total_end_ms, first + SEARCH_MARGIN_MS)
    parts = max(1, math.ceil(end / TILE_MAX_MS))
    edges = [end * k // parts // 100 * 100 for k in range(parts)] + [end]
    return [(a, b) for a, b in zip(edges, edges[1:]) if b > a]


def fill_mid_p0(draft):
    """A P0 span with a dressing phase on both sides takes the phase before it.

    The prompt already says mid-task gaps are not P0, yet on Dev68 Stage 1 kept labelling long
    stretches of out-of-view fastening as "finished" P0 before returning to the same phase.
    """
    spans = list(draft)
    for i in range(1, len(spans) - 1):
        if spans[i][0] == "P0" and spans[i - 1][0] in DRESSING and spans[i + 1][0] in DRESSING:
            spans[i] = (spans[i - 1][0], *spans[i][1:])
    return spans


def overlay(draft, found, total_end_ms):
    """Draft spans with each found P1 interval written over draft P0-P3 frames."""
    cells = []
    for label, start, end in draft:
        cells += [[label, None] for _ in range(start // 100, end // 100)]
    n = math.ceil(total_end_ms / 100)
    cells = (cells + [[draft[-1][0], None]] * n)[:n]
    for start_ms, end_ms, reason in found:
        for i in range(start_ms // 100, min(n, end_ms // 100)):
            if cells[i][0] in REPLACEABLE:
                cells[i] = ["P1", reason]
    spans = []
    for i, (label, reason) in enumerate(cells):
        if spans and spans[-1][0] == label:
            spans[-1][2] = (i + 1) * 100
        else:
            spans.append([label, i * 100, (i + 1) * 100, reason])
    spans[-1][2] = total_end_ms
    return [tuple(span) for span in spans]


def run_coarse_p1(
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
    width = min(settings["width"], TILE_WIDTH)
    tiles = []
    for index, (a, b) in enumerate(search_tiles(draft, total_end_ms)):
        times, step = tile_times(a, b, by_time)
        for t in times:
            image(by_time[t], width)
        tiles.append({"index": index, "start_ms": a, "end_ms": b, "times_ms": times, "step": step})

    total_requests = 1 + len(tiles)
    done = 1
    lock = threading.Lock()
    progress(done, total_requests, "requesting")

    def search(tile):
        nonlocal done
        check_cancel_fn(cancel_event)
        a, b = tile["start_ms"], tile["end_ms"]
        content = [
            {
                "type": "text",
                "text": prompts.render_p1(
                    prompt,
                    garment=garment,
                    duration_s=duration_ms / 1000,
                    draft=draft_text,
                    w0_s=a / 1000,
                    w1_s=b / 1000,
                    tile_draft=describe(clip(draft, a, b)),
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
            validate_p1(a / 1000, b / 1000),
            'Return only the JSON object with a "p1" list (empty if there is no P1).',
            label=(
                f"P1 search {tile['index'] + 1}/{len(tiles)} · {a / 1000:.1f}-{b / 1000:.1f}s "
                f"({len(tile['times_ms'])} frames)"
            ),
            on_event=emit,
            reasoning=settings.get("reasoning", "off"),
            cancel_event=cancel_event,
        )
        found = []
        if status == "valid":
            for item in value["p1"]:
                start, end = max(a, _grid(item["start_s"])), min(b, _grid(item["end_s"]))
                if end > start:
                    found.append((start, end, item["reason"].strip()))
        with lock:
            done += 1
            progress(done, total_requests, "requesting")
        return {
            **tile,
            "status": status,
            "p1": found,
            "error": error,
            "raw": raw,
            "attempts": attempts,
        }

    with ThreadPoolExecutor(max(1, min(settings["workers"], len(tiles)))) as pool:
        searched = list(pool.map(search, tiles))

    found = [item for tile in searched for item in tile["p1"]]
    windows = []
    for label, start, end, reason in overlay(fill_mid_p0(draft), found, total_end_ms):
        target = min(start, max_grid_ms)
        windows.append(
            {
                "start_ms": start,
                "end_ms": end,
                "target_ms": target,
                "actual_target_ms": by_time[target]["actual_ms"]
                if target in by_time
                else float(target),
                "context_ms": [],
                "label": label,
                "status": "valid",
                "reason": reason,
                "error": None,
                "raw": None,
                "attempts": [],
            }
        )
    # On disk only: both stages' answers, for Stage 1 vs Stage 2 comparisons.
    windows[0]["stage1"] = {"context_ms": s1["times"], "raw": s1["raw"], "attempts": s1["attempts"]}
    windows[0]["draft"] = [list(span) for span in draft]
    windows[0]["stage2"] = [
        {
            key: tile[key]
            for key in ("start_ms", "end_ms", "times_ms", "status", "p1", "error", "raw")
        }
        for tile in searched
    ]

    counts = {
        s: sum(item == s for item in ["valid", *[t["status"] for t in searched]])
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
