"""Private comparison snapshots, stored alongside other local workspace data."""

import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .comparison_reviews import ComparisonReviewNote
from .storage import LOCK, WORK, atomic_json, read_json

FOLDER = WORK / "comparisons"


class ComparisonInterval(BaseModel):
    start_ms: float = Field(ge=0, allow_inf_nan=False)
    end_ms: float = Field(gt=0, allow_inf_nan=False)
    phase: str | None

    @model_validator(mode="after")
    def ordered(self):
        if self.end_ms <= self.start_ms:
            raise ValueError("An interval must end after it starts.")
        return self


class ComparisonRecord(BaseModel):
    video_id: str
    source_hash: str = Field(min_length=1)
    duration_ms: float = Field(ge=0, allow_inf_nan=False)
    labels_version: str
    intervals: list[ComparisonInterval]
    source_kind: Literal["human", "vlm"] | None = None
    run_id: str | None = None
    model: str | None = None
    prompt_id: str | None = None


class ComparisonSlot(BaseModel):
    name: str
    sourceLabel: str
    records: list[ComparisonRecord] = Field(min_length=1)
    selectedRecordKey: str = ""


class ComparisonSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    slot_a: ComparisonSlot
    slot_b: ComparisonSlot
    selected_key: str = ""
    page: int = Field(default=1, ge=1)
    page_size: Literal[5, 10, 15, 20] = 10
    review_notes: list[ComparisonReviewNote] = Field(default_factory=list)

    @model_validator(mode="after")
    def named(self):
        if len({note.id for note in self.review_notes}) != len(self.review_notes):
            raise ValueError("Review note IDs must be unique.")
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("Enter a comparison name.")
        return self


def path(snapshot_id):
    try:
        if str(uuid.UUID(snapshot_id)) != snapshot_id:
            raise ValueError
    except ValueError:
        raise FileNotFoundError("Comparison not found.") from None
    return FOLDER / f"{snapshot_id}.json"


def summary(value):
    return {key: value[key] for key in ("id", "name", "created_at")} | {
        "name_a": value["slot_a"]["name"],
        "name_b": value["slot_b"]["name"],
        "count_a": len(value["slot_a"]["records"]),
        "count_b": len(value["slot_b"]["records"]),
        "updated_at": value.get("updated_at"),
    }


def create(body):
    value = body.model_dump() | {
        "id": str(uuid.uuid4()),
        "schema_version": 1,
        "created_at": datetime.now(UTC).isoformat(),
    }
    with LOCK:
        atomic_json(path(value["id"]), value)
    return summary(value)


def get(snapshot_id):
    with LOCK:
        file = path(snapshot_id)
        if not file.exists():
            raise FileNotFoundError("Comparison not found.")
        return read_json(file)


def listing():
    with LOCK:
        return sorted(
            [summary(read_json(file)) for file in FOLDER.glob("*.json")],
            key=lambda item: item.get("updated_at") or item["created_at"],
            reverse=True,
        )


def delete(snapshot_id):
    with LOCK:
        get(snapshot_id)
        path(snapshot_id).unlink()


def update(snapshot_id, body):
    with LOCK:
        previous = get(snapshot_id)
        value = previous | body.model_dump() | {"updated_at": datetime.now(UTC).isoformat()}
        atomic_json(path(snapshot_id), value)
        return summary(value)


class ReviewExportInput(BaseModel):
    snapshot: ComparisonSnapshot
    comparison_id: str | None = None
