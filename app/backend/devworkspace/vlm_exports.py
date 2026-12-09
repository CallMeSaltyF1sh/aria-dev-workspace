"""VLM run exports for comparison with annotations: final phases plus run metadata only."""

import csv
import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import PurePosixPath

from . import services, vlm
from .annotation_exports import csv_safe
from .storage import asset_row

FIELDS = [
    "export_schema_version",
    "video_id",
    "asset_id",
    "source_hash",
    "run_id",
    "run_created_at",
    "mode",
    "provider",
    "model",
    "api_url",
    "reasoning",
    "garment",
    "prompt_id",
    "prompt_hash",
    "run_status",
    "start_ms",
    "end_ms",
    "start_s",
    "end_s",
    "phase",
    "phase_name",
]


def build(refs=None):
    """`refs`: ["<asset_id>/<run_id>", ...]; None exports every saved run."""
    if refs:
        pairs = []
        for ref in dict.fromkeys(refs):
            asset_id, _, run_id = ref.partition("/")
            pairs.append((asset_row(asset_id), run_id))
    else:
        pairs = [
            (asset, run["id"]) for asset in services.list_assets() for run in vlm.runs(asset["id"])
        ]
    records = []
    for asset, run_id in pairs:
        run = vlm.get(asset["id"], run_id)
        settings = run["settings"]
        records.append(
            {
                "video_id": asset["path"],
                "asset_id": asset["id"],
                "source_hash": run["source_hash"],
                "run_id": run["id"],
                "run_created_at": run["created_at"],
                "mode": run["mode"],
                "provider": run["provider"],
                "model": settings["model"],
                "api_url": run.get("api_url", ""),
                "reasoning": settings.get("reasoning", "off"),
                "garment": settings.get("garment", ""),
                # Runs saved before prompt versions all used v1's wording.
                "prompt_id": run.get("prompt_id", "v1"),
                "prompt_hash": run["prompt_hash"],
                "run_status": run["status"],
                "counts": run["counts"],
                "phases": [
                    {"start_ms": p["start_ms"], "end_ms": p["end_ms"], "phase": p["label"]}
                    for p in run["phases"]
                ],
            }
        )
    records.sort(key=lambda record: (record["video_id"], record["run_created_at"]))
    return holding(
        {
            "schema_version": 1,
            "kind": "vlm_run_export",
            "exported_at": datetime.now(UTC).isoformat(),
            "interval_convention": "[start_ms,end_ms)",
            "label_sets": {services.LABELS_VERSION: services.PHASES},
        },
        records,
    )


def holding(value, records):
    """`value` narrowed to `records`, with counts to match."""
    return value | {
        "counts": {
            "run_count": len(records),
            "segment_count": sum(len(r["phases"]) for r in records),
        },
        "records": records,
    }


def file_name(record, format):
    """`<video name>_<run id>.<format>`: the recording stays recognisable and runs never clash."""
    return f"{PurePosixPath(record['video_id']).stem}_{record['run_id']}.{format}"


def package(value, format, *, batch=False):
    """(content, filename, media type): one file for one run, else a zip with one file per run."""
    records = [record for record in value["records"] if record["phases"]]
    if not records:
        raise ValueError("The selected VLM runs have no phases to export.")
    if batch and format == "csv":
        name = f"vlm_{len(records)}-runs_{value['exported_at'][:10]}.csv"
        return render(holding(value, records), format), name, MEDIA_TYPES[format]
    if len(records) == 1 and not batch:
        content = render(holding(value, records), format)
        return content, file_name(records[0], format), MEDIA_TYPES[format]
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for record in records:
            archive.writestr(file_name(record, format), render(holding(value, [record]), format))
    name = f"vlm_{len(records)}-runs_{format}_{value['exported_at'][:10]}.zip"
    return stream.getvalue(), name, "application/zip"


MEDIA_TYPES = {"csv": "text/csv", "json": "application/json"}


def render(value, format):
    if not any(record["phases"] for record in value["records"]):
        raise ValueError("The selected VLM runs have no phases to export.")
    if format == "json":
        return json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=FIELDS)
    writer.writeheader()
    for record in value["records"]:
        metadata = {key: record[key] for key in FIELDS if key in record}
        for phase in record["phases"]:
            writer.writerow(
                csv_safe(
                    {
                        **metadata,
                        **phase,
                        "export_schema_version": value["schema_version"],
                        "start_s": f"{phase['start_ms'] / 1000:.3f}",
                        "end_s": f"{phase['end_ms'] / 1000:.3f}",
                        "phase_name": services.PHASES.get(phase["phase"], {}).get("name", ""),
                    }
                )
            )
    return stream.getvalue().encode("utf-8-sig")
