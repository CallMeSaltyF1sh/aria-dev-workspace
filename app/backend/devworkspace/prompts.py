"""Versioned VLM prompts kept as JSON files in the repository's `prompts/` folder.

A version is never edited in place: runs record which version and hash they used, so a
change is saved as a new file. Only the wording is editable. The description of the input
frames and the JSON answer format are fixed here, so every version stays parseable and
uses the same labels.
"""

import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path

DIR = Path(os.environ.get("PROMPTS_DIR", Path(__file__).resolve().parents[3] / "prompts"))
EDITABLE = ("context", "phases", "guidance")
LABELS = ["P0", "P1", "P2", "P3", "P4", "P5", "P6", "unclear"]
LEGACY_LABELS = ["P0", "P1", "P2", "P3", "P4", "unclear"]

GARMENT_PROMPTS: dict[str, str] = {
    "G1": "button-up shirt",
    "G2": "zip-up jacket",
    "G3": "short-sleeve T-shirt",
    "G4": "tie-front cardigan",
    "G5": "belted coat",
}


def garment_prompt(garment: str) -> str:
    """Resolve a garment ID (G1-G5) to its natural-language prompt text."""
    return GARMENT_PROMPTS.get(garment, garment)


INPUT = """The clip is shown as {n} frames in time order, one every {step:g} s. Each frame is preceded
by its timestamp. The frame marked [TARGET] is at t={target:.2f} s; the other frames are
context only."""
TASK = "Classify the action at the TARGET frame into exactly one phase:"
EXAMPLE = {"garment": "G2", "n": 9, "step": 0.5, "target": 12.3}
EXAMPLE_COARSE = {"garment": "G2", "duration_s": 60.0, "n": 60, "step": 1.0}
EXAMPLE_BOUNDARY = {
    "garment": "G2",
    "from_label": "P3",
    "to_label": "P4",
    "approx_s": 24.0,
    "w0_s": 22.8,
    "w1_s": 25.2,
    "n": 25,
}


def _labels_for(value):
    phases = value.get("phases", "")
    if all(re.search(rf"^{label}\b", phases, re.M) for label in LABELS):
        return LABELS
    return LEGACY_LABELS


def _label_union(labels):
    return " | ".join(f'"{label}"' for label in labels)


def _output_format(labels):
    return (
        "Return only a JSON object in this format:\n"
        f'{{{{"label": {_label_union(labels)},\n'
        ' "reason": "<one short sentence describing the visible action at the TARGET frame>"}}'
    )


def template(value):
    """Full template with `{garment}`, `{n}`, `{step}`, `{target}` and `{phases}` holes."""
    output = _output_format(_labels_for(value))
    return f"{value['context']}\n{INPUT}\n\n{TASK}\n{{phases}}\n\n{value['guidance']}\n\n{output}"


def content_hash(value):
    return hashlib.sha256((template(value) + value["phases"]).encode()).hexdigest()[:12]


def render(value, garment, n, step, target):
    return template(value).format(
        garment=garment_prompt(garment), n=n, step=step, target=target, phases=value["phases"]
    )


def render_coarse(value, garment, duration_s, n, step):
    garment_text = garment_prompt(garment)
    context = value["context"].format(garment=garment_text)
    guidance = value["guidance"].format(garment=garment_text)
    label_union = _label_union(_labels_for(value))
    return f"""{context}
The full recording ({duration_s:.1f} s total) is shown as {n} frames in chronological order, sampled every {step:g} s. Each frame is preceded by its timestamp.

Dressing phases:
{value['phases']}

Labelling guidance:
{guidance}
(Segment the full timeline from 0.0 s to {duration_s:.1f} s into contiguous phases using the criteria above. Allow genuine phase reversals, retries, and skipped phases whenever the visible action changes; only ignore momentary micro-pauses or minor grip shifts within an ongoing action. Adjacent segments must have different labels and cover [0.0, {duration_s:.1f}] without gaps.)

Return only a JSON object in this format:
{{"segments": [
  {{"label": {label_union},
    "start_s": <number>,
    "end_s": <number>,
    "reason": "<one short sentence summarizing the visible action in this segment>"}}
]}}"""


def render_boundary(value, garment, from_label, to_label, approx_s, w0_s, w1_s, n):
    garment_text = garment_prompt(garment)
    context = value["context"].format(garment=garment_text)
    guidance = value["guidance"].format(garment=garment_text)
    return f"""{context}

Dressing phases:
{value['phases']}

Labelling guidance:
{guidance}

In the full-video overview, the action transitions from {from_label} to {to_label} near t={approx_s:.1f} s.
Below are {n} consecutive high-rate frames every 0.1 s from t={w0_s:.1f} s to t={w1_s:.1f} s.

Identify the exact timestamp (at 0.1 s precision, chosen from the frame timestamps shown below) of the FIRST frame where {to_label} begins.

Return only a JSON object in this format:
{{"transition_s": <number between {w0_s:.1f} and {w1_s:.1f}>,
  "reason": "<one short sentence describing the exact visual cue at transition_s>"}}"""


def render_tile(value, garment, duration_s, draft, w0_s, w1_s, tile_draft, n, step):
    """Stage 2 of coarse_tiles: re-segment one part of the recording, given the Stage 1 draft."""
    garment_text = garment_prompt(garment)
    context = value["context"].format(garment=garment_text)
    guidance = value["guidance"].format(garment=garment_text)
    label_union = _label_union(_labels_for(value))
    return f"""{context}

The full recording is {duration_s:.1f} s long. A first pass over sparsely sampled frames produced this draft timeline of the whole recording (it may contain mistakes):
{draft}

Dressing phases:
{value['phases']}

Labelling guidance:
{guidance}

Now look closely at the part from t={w0_s:.1f} s to t={w1_s:.1f} s. It is shown below as {n} frames in chronological order, about every {step:g} s, each preceded by its timestamp. In the draft, this part is labelled:
{tile_draft}

Check the draft against these frames. Keep it where it matches what you see. Where the frames show otherwise, correct a label, add a phase change the draft missed, remove a phase change that does not happen, or move a boundary. Ignore momentary micro-pauses or minor grip shifts within an ongoing action.

Segment this part from {w0_s:.1f} s to {w1_s:.1f} s into contiguous phases. Adjacent segments must have different labels and cover [{w0_s:.1f}, {w1_s:.1f}] without gaps.

Return only a JSON object in this format:
{{"segments": [
  {{"label": {label_union},
    "start_s": <number>,
    "end_s": <number>,
    "reason": "<one short sentence summarizing the visible action in this segment>"}}
]}}"""


def render_p1(value, garment, duration_s, draft, w0_s, w1_s, tile_draft, n, step):
    """Stage 2 of coarse_p1: look for P1 (locating the mannequin) in one part of the recording."""
    garment_text = garment_prompt(garment)
    context = value["context"].format(garment=garment_text)
    guidance = value["guidance"].format(garment=garment_text)
    return f"""{context}

The full recording is {duration_s:.1f} s long. A first pass over sparsely sampled frames produced this draft timeline of the whole recording (it may contain mistakes, and it may miss short phases):
{draft}

Dressing phases:
{value['phases']}

Labelling guidance:
{guidance}

Now look closely at the part from t={w0_s:.1f} s to t={w1_s:.1f} s. It is shown below as {n} frames in chronological order, about every {step:g} s, each preceded by its timestamp. In the draft, this part is labelled:
{tile_draft}

Your only task is to find every interval in this part where the wearer does P1 Locate Mannequin: reaching out or feeling around by hand to find where the mannequin stands, with an empty hand or while holding the garment. P1 can last only 2-3 s. Touching or holding a shoulder to place the garment onto it is P4, not P1. If there is no P1 in this part, return an empty list.

Return only a JSON object in this format:
{{"p1": [
  {{"start_s": <number between {w0_s:.1f} and {w1_s:.1f}>,
    "end_s": <number between {w0_s:.1f} and {w1_s:.1f}>,
    "reason": "<one short sentence describing the visible search for the mannequin>"}}
]}}"""


def check(value, *, allow_legacy=False):
    for key in EDITABLE:
        text = value.get(key)
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"{key.capitalize()} must not be empty.")
        allowed = "{garment}" if key != "phases" else ""
        rest = text.replace(allowed, "") if allowed else text
        if "{" in rest or "}" in rest:
            raise ValueError(
                f"{key.capitalize()} may use {{garment}} but no other braces."
                if allowed
                else "Phases may not contain braces."
            )
    missing = [label for label in LABELS if not re.search(rf"^{label}\b", value["phases"], re.M)]
    if missing:
        if allow_legacy and all(
            re.search(rf"^{label}\b", value["phases"], re.M) for label in LEGACY_LABELS
        ):
            return
        raise ValueError(
            "Phases must define every label at the start of a line: " + ", ".join(missing)
        )


def number(prompt_id):
    match = re.fullmatch(r"v([1-9][0-9]*)", prompt_id)
    if not match:
        raise FileNotFoundError("Prompt version not found.")
    return int(match.group(1))


def full(value):
    return value | {
        "hash": content_hash(value),
        "template": template(value),
        "example": render(value, **EXAMPLE),
        "example_coarse": render_coarse(value, **EXAMPLE_COARSE),
        "example_boundary": render_boundary(value, **EXAMPLE_BOUNDARY),
        "file": f"prompts/{value['id']}.json",
    }


def get(prompt_id):
    path = DIR / f"v{number(prompt_id)}.json"
    if not path.is_file():
        raise FileNotFoundError("Prompt version not found.")
    value = json.loads(path.read_text())
    check(value, allow_legacy=True)
    return full(value)


def listing():
    values = [
        get(path.stem) for path in DIR.glob("v*.json") if re.fullmatch(r"v[1-9][0-9]*", path.stem)
    ]
    values.sort(key=lambda value: number(value["id"]), reverse=True)
    return [
        {key: value[key] for key in ("id", "name", "based_on", "created_at", "note", "hash")}
        for value in values
    ]


def latest():
    values = listing()
    if not values:
        raise FileNotFoundError("No prompt versions in prompts/.")
    return values[0]["id"]


def preview(value):
    check(value)
    return {
        "hash": content_hash(value),
        "example": render(value, **EXAMPLE),
        "example_coarse": render_coarse(value, **EXAMPLE_COARSE),
        "example_boundary": render_boundary(value, **EXAMPLE_BOUNDARY),
    }


def create(value):
    check(value)
    get(value["based_on"])
    digest = content_hash(value)
    same = next((p["id"] for p in listing() if p["hash"] == digest), None)
    if same:
        raise ValueError(f"The wording is identical to {same}; change something first.")
    prompt_id = f"v{max([number(p['id']) for p in listing()] or [0]) + 1}"
    record = {
        "id": prompt_id,
        "name": value["name"].strip(),
        "based_on": value["based_on"],
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "note": value.get("note", "").strip(),
        **{key: value[key] for key in EDITABLE},
    }
    # "x": never overwrite a version that appeared meanwhile.
    try:
        with (DIR / f"{prompt_id}.json").open("x") as stream:
            json.dump(record, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except FileExistsError as error:
        raise RuntimeError(f"{prompt_id} was just saved by someone else; save again.") from error
    return get(prompt_id)
