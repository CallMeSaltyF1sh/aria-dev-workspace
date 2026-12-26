"""Versioned exports of human review notes, separate from the annotation labels."""

import csv
import io
import json
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .annotation_exports import csv_safe

IssueType = Literal[
    "boundary_timing",
    "phase_confusion",
    "missed_action",
    "extra_action",
    "annotation_issue",
    "insufficient_evidence",
    "other",
]
Assessment = Literal["a_more_plausible", "b_more_plausible", "both_problematic", "uncertain"]


class ReviewSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    source_label: str
    video_id: str
    source_kind: Literal["human", "vlm"] | None = None
    run_id: str | None = None
    model: str | None = None
    prompt_id: str | None = None
    labels_version: str


class ComparisonReviewNote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    source_hash: str = Field(min_length=1)
    start_ms: float = Field(ge=0, allow_inf_nan=False)
    end_ms: float = Field(gt=0, allow_inf_nan=False)
    phase_a: str | None
    phase_b: str | None
    side_a: ReviewSource
    side_b: ReviewSource
    issue_type: IssueType = "other"
    assessment: Assessment = "uncertain"
    comment: str = Field(min_length=1, max_length=8000)
    reviewer: str = Field(default="", max_length=120)
    created_at: str
    updated_at: str

    @model_validator(mode="after")
    def valid_note(self):
        UUID(self.id)
        if self.end_ms <= self.start_ms:
            raise ValueError("A review interval must end after it starts.")
        if self.phase_a == self.phase_b:
            raise ValueError("A diff review must reference different A/B phases.")
        self.comment = self.comment.strip()
        self.reviewer = self.reviewer.strip()
        if not self.comment:
            raise ValueError("Enter a review comment.")
        for value in (self.created_at, self.updated_at):
            if datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is None:
                raise ValueError("Review timestamps must include a timezone.")
        return self


def _spans(a, b):
    points = sorted(
        {0, max(a["duration_ms"], b["duration_ms"])}
        | {
            value
            for record in (a, b)
            for interval in record["intervals"]
            for value in (interval["start_ms"], interval["end_ms"])
        }
    )
    spans = []
    for start, end in zip(points, points[1:]):
        phases = [
            next(
                (
                    i["phase"]
                    for i in r["intervals"]
                    if i["start_ms"] <= (start + end) / 2 < i["end_ms"]
                ),
                None,
            )
            for r in (a, b)
        ]
        if phases[0] == phases[1]:
            continue
        if spans and spans[-1][1] == start and spans[-1][2:] == phases:
            spans[-1][1] = end
        else:
            spans.append([start, end, *phases])
    return spans


def anchor_status(note, snapshot):
    records = []
    for side in ("a", "b"):
        ref = note[f"side_{side}"]
        record = next(
            (
                r
                for r in snapshot[f"slot_{side}"]["records"]
                if r["source_hash"] == note["source_hash"]
                and r["video_id"] == ref["video_id"]
                and r.get("run_id") == ref.get("run_id")
            ),
            None,
        )
        if record is None:
            return "stale"
        records.append(record)
    anchor = [note["start_ms"], note["end_ms"], note["phase_a"], note["phase_b"]]
    return "current" if anchor in _spans(*records) else "stale"


def export(snapshot, format, comparison_id=None):
    if not snapshot.get("review_notes"):
        raise ValueError("No review notes to export.")
    notes = [
        note
        | {
            "duration_ms": note["end_ms"] - note["start_ms"],
            "start_s": note["start_ms"] / 1000,
            "end_s": note["end_ms"] / 1000,
            "anchor_status": anchor_status(note, snapshot),
        }
        for note in snapshot["review_notes"]
    ]
    notes.sort(key=lambda n: (n["source_hash"], n["start_ms"], n["id"]))
    value = {
        "schema_version": 1,
        "kind": "comparison_diff_review_export",
        "exported_at": datetime.now(UTC).isoformat(),
        "time_unit": "ms",
        "time_reference": "recording_relative",
        "interval_convention": "[start_ms,end_ms)",
        "scope": "all_current_view_notes",
        "comparison_id": comparison_id,
        "comparison_name": snapshot["name"],
        "note_count": len(notes),
        "notes": notes,
    }
    if format == "json":
        content = json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")
    else:
        rows = []
        for note in notes:
            row = {
                key: value[key]
                for key in (
                    "schema_version",
                    "exported_at",
                    "comparison_id",
                    "comparison_name",
                    "time_unit",
                    "time_reference",
                    "interval_convention",
                )
            }
            row.update({key: val for key, val in note.items() if key not in {"side_a", "side_b"}})
            for side in ("a", "b"):
                row.update({f"{side}_{key}": val for key, val in note[f"side_{side}"].items()})
            rows.append(row)
        stream = io.StringIO(newline="")
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(csv_safe(row) for row in rows)
        content = stream.getvalue().encode("utf-8-sig")
    return content, f"comparison_reviews_{value['exported_at'][:10]}.{format}"
