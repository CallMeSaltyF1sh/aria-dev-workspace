import os
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from alembic import command
from alembic.config import Config
from fastapi import FastAPI, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update

from . import (
    media,
    services,
    folder_picker,
    frame_sets,
    annotation_exports,
    comparisons,
    comparison_reviews,
    annotation_imports,
    prompts,
    vlm,
    vlm_exports,
    vrs_export,
    vlm_batches,
)
from .responses import (
    AssetOutput,
    DeletionOutput,
    DraftOutput,
    FolderOutput,
    FrameSetOutput,
    FramePageOutput,
    JobOutput,
    LibraryOutput,
    AnnotationExportSummary,
    AnnotationExportItem,
    VlmConfigOutput,
    PromptOutput,
    PromptPreview,
    PromptSummary,
    VlmRunOutput,
    VlmRunSummary,
    VlmRunListItem,
    AnnotationImportPreview,
    AnnotationImportResult,
    VrsFileOutput,
    VlmBatchOutput,
)
from .storage import (
    DATA,
    LOCK,
    ROOT,
    WORK,
    add_folder,
    asset_row,
    assets,
    digest,
    engine,
    jobs,
    list_folders,
    remove_folder,
    rename_folder,
    source_path,
)


@asynccontextmanager
async def lifespan(_):
    command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
    annotation_imports.recover_pending()
    with engine.begin() as connection:
        connection.execute(
            update(jobs)
            .where(jobs.c.status.in_(["queued", "running"]))
            .values(status="interrupted", error="The service restarted. Retry this operation.")
        )
    yield


app = FastAPI(title="Dev Workspace", lifespan=lifespan)


@app.middleware("http")
async def local_only(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and origin not in {
        None,
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    }:
        return JSONResponse({"detail": "Origin not allowed."}, status_code=403)
    return await call_next(request)


@app.exception_handler(ValueError)
async def invalid(_, error):
    return JSONResponse({"detail": str(error)}, status_code=400)


@app.exception_handler(FileNotFoundError)
async def missing(_, error):
    return JSONResponse({"detail": str(error)}, status_code=404)


@app.exception_handler(RuntimeError)
async def conflict(_, error):
    return JSONResponse({"detail": str(error)}, status_code=409)


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "ffprobe": bool(shutil.which("ffprobe")),
    }


@app.get("/api/library", response_model=LibraryOutput)
def library():
    return {
        "assets": services.list_assets(),
        "directories": services.list_directories(),
        "folders": list_folders(),
        "phases": services.PHASES,
    }


class FolderCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str
    name: str | None = None


class FolderRenameInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)


class FolderPickOutput(BaseModel):
    path: str | None = None


@app.get("/api/folders", response_model=list[FolderOutput])
def folders_list():
    return list_folders()


@app.post("/api/folders", response_model=LibraryOutput)
def folders_add(body: FolderCreateInput):
    add_folder(body.path, body.name)
    services.scan()
    return library()


@app.patch("/api/folders/{folder_id}", response_model=LibraryOutput)
def folders_rename(folder_id: str, body: FolderRenameInput):
    rename_folder(folder_id, body.name)
    return library()


@app.delete("/api/folders/{folder_id}", response_model=LibraryOutput)
def folders_remove(folder_id: str):
    remove_folder(folder_id)
    services.scan()
    return library()


@app.post("/api/folders/pick", response_model=FolderPickOutput)
def folders_pick():
    return {"path": folder_picker.pick_folder()}


@app.post("/api/scan", response_model=LibraryOutput)
def scan():
    services.scan()
    return library()


@app.get("/api/annotations/export-summary", response_model=AnnotationExportSummary)
def annotation_export_summary(asset_id: str | None = None):
    return annotation_exports.build([asset_id] if asset_id else None)["counts"]


@app.get("/api/annotations/exportable", response_model=list[AnnotationExportItem])
def annotation_exportable():
    return [
        {key: record[key] for key in ("asset_id", "video_id", "saved_at", "source_status")}
        | {
            "segment_count": len(record["intervals"]),
            "unlabeled_count": sum(i["phase"] is None for i in record["intervals"]),
        }
        for record in annotation_exports.build()["records"]
    ]


@app.get("/api/annotations/export")
def annotation_export(format: Literal["csv", "json"], asset_id: list[str] | None = Query(None)):
    value = annotation_exports.build(asset_id)
    if asset_id and len(value["records"]) < len(set(asset_id)):
        raise ValueError("Some selected recordings have no saved labeled annotation.")
    content, filename, media_type = annotation_exports.package(value, format, asset_id)
    fallback = filename.encode("ascii", "replace").decode().replace("?", "_").replace('"', "_")
    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename)}"
            ),
            "Cache-Control": "no-store",
        },
    )


@app.post("/api/annotations/import-preview", response_model=AnnotationImportPreview)
def annotation_import_preview(file: UploadFile = File()):
    return annotation_imports.preview(annotation_imports.parse(file.file.read()))


@app.post("/api/annotations/import", response_model=AnnotationImportResult)
def annotation_import(
    file: UploadFile = File(),
    token: str = Form(),
    overwrite: list[str] = Form(default=[]),
):
    return annotation_imports.apply(file.file.read(), token, overwrite)


@app.get("/api/comparisons")
def comparison_list():
    return comparisons.listing()


@app.post("/api/comparisons")
def comparison_create(body: comparisons.ComparisonSnapshot):
    return comparisons.create(body)


@app.post("/api/comparisons/reviews/export")
def comparison_reviews_export(body: comparisons.ReviewExportInput, format: Literal["json", "csv"]):
    content, name = comparison_reviews.export(body.snapshot.model_dump(), format, body.comparison_id)
    return Response(
        content,
        media_type="application/json" if format == "json" else "text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"},
    )


@app.get("/api/comparisons/{snapshot_id}")
def comparison_get(snapshot_id: str):
    return comparisons.get(snapshot_id)


@app.put("/api/comparisons/{snapshot_id}")
def comparison_update(snapshot_id: str, body: comparisons.ComparisonSnapshot):
    return comparisons.update(snapshot_id, body)


@app.delete("/api/comparisons/{snapshot_id}")
def comparison_delete(snapshot_id: str):
    comparisons.delete(snapshot_id)
    return {"deleted": 1}


@app.get("/api/annotations/records")
def annotation_records():
    return [
        {
            "video_id": record["video_id"],
            "source_hash": record["source_hash"],
            "duration_ms": record["duration_ms"],
            "labels_version": record["labels_version"],
            "intervals": record["intervals"],
            "source_kind": "human",
        }
        for record in annotation_exports.build()["records"]
    ]


@app.post("/api/annotations/parse")
def annotation_parse(file: UploadFile = File()):
    return annotation_imports.parse_for_compare(file.file.read())


class DirectoryInput(BaseModel):
    path: str
    new_name: str | None = None


@app.post("/api/directories", response_model=LibraryOutput)
def directory_create(body: DirectoryInput):
    with LOCK:
        path = source_path(body.path)
        if path == DATA:
            raise ValueError("Choose a child folder.")
        if path.exists():
            raise ValueError("Folder already exists.")
        path.mkdir(parents=True)
    return library()


@app.patch("/api/directories", response_model=LibraryOutput)
def directory_rename(body: DirectoryInput):
    with LOCK:
        old = source_path(body.path, exists=True)
        if old == DATA or not body.new_name or "/" in body.new_name or "\\" in body.new_name:
            raise ValueError("Choose a child folder and a valid name.")
        new = source_path((old.parent.relative_to(DATA) / body.new_name).as_posix())
        if new.exists():
            raise ValueError("A file or folder with this name already exists.")
        services.ensure_idle(
            [
                row["id"]
                for row in services.list_assets()
                if source_path(row["path"]).is_relative_to(old)
            ]
        )
        old.rename(new)
        services.scan()
    return library()


@app.post("/api/import", response_model=LibraryOutput)
def import_media(
    file: UploadFile = File(),
    directory: str = Form(""),
    name: str = Form(""),
    allow_duplicate: bool = Form(False),
):
    filename = name or file.filename
    if not filename or Path(filename).name != filename or "\\" in filename:
        raise ValueError("Invalid file name.")
    if Path(filename).suffix.lower() != ".mp4":
        raise ValueError("Choose an MP4 recording. Convert VRS files on the VRS → MP4 page.")
    with LOCK:
        folder = source_path(directory, exists=True)
        destination = source_path((folder.relative_to(DATA) / filename).as_posix())
        if destination.exists():
            raise RuntimeError("A file with this name already exists. Skip it or enter a new name.")
        temporary = folder / f".{uuid.uuid4()}.pending"
        try:
            with temporary.open("xb") as output:
                shutil.copyfileobj(file.file, output, 1024 * 1024)
                output.flush()
                os.fsync(output.fileno())
            if destination.exists():
                raise RuntimeError("Destination appeared during import.")
            file_hash = digest(temporary)
            if not allow_duplicate and any(
                row["hash"] == file_hash and not row["missing"] for row in services.list_assets()
            ):
                raise RuntimeError(
                    "Identical content already exists. Enable Keep duplicate content to import this copy."
                )
            temporary.rename(destination)
            services.scan()
        finally:
            temporary.unlink(missing_ok=True)
    return library()


class DeleteInput(BaseModel):
    ids: list[str] = []
    directory: str | None = None
    token: str | None = None


@app.post("/api/deletion-preview", response_model=DeletionOutput)
def deletion_preview(body: DeleteInput):
    return services.deletion_preview(body.ids, body.directory)


@app.post("/api/delete", response_model=LibraryOutput)
def delete(body: DeleteInput):
    if not body.token:
        raise ValueError("Review the deletion first.")
    services.delete_files(body.ids, body.directory, body.token)
    return library()


@app.get("/api/assets/{asset_id}", response_model=AssetOutput)
def asset_detail(asset_id: str):
    return services.ensure_study_metadata(asset_id)


class StudyInput(BaseModel):
    participant: str = ""
    trial: str = ""
    garment: Literal["", "G1", "G2", "G3", "G4", "G5", "shirt", "jacket"] = ""
    condition: Literal["", "with vision", "without vision", "sighted", "touch-only"] = ""
    split: Literal["", "development", "test", "training"] = ""
    overlay: Literal["", "clean", "annotated"] = ""


@app.put("/api/assets/{asset_id}/study", response_model=AssetOutput)
def study(asset_id: str, body: StudyInput):
    asset_row(asset_id)
    with engine.begin() as connection:
        connection.execute(
            update(assets).where(assets.c.id == asset_id).values(study=body.model_dump())
        )
    return asset_row(asset_id)


@app.get("/api/assets/{asset_id}/media")
def recording(asset_id: str):
    asset = asset_row(asset_id)
    path = source_path(asset["path"], exists=True)
    proxy = WORK / "previews" / asset_id / asset["hash"] / "preview.mp4"
    if proxy.exists():
        path = proxy
    return FileResponse(path, media_type="video/mp4")


@app.get("/api/assets/{asset_id}/timestamps", response_model=list[float])
def timestamps(asset_id: str):
    asset = asset_row(asset_id)
    path = source_path(asset["path"], exists=True)
    return media.mp4_times(str(path), asset["fingerprint"])


class Interval(BaseModel):
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    phase: Literal["P0", "P1", "P2", "P3", "P4", "P5", "P6", "unclear"] | None


class DraftInput(BaseModel):
    revision: int = Field(ge=0)
    intervals: list[Interval]


@app.get("/api/assets/{asset_id}/annotation", response_model=DraftOutput)
def annotation(asset_id: str):
    return services.get_draft(asset_id)


@app.put("/api/assets/{asset_id}/annotation", response_model=DraftOutput)
def save_annotation(asset_id: str, body: DraftInput):
    return services.save_draft(
        asset_id, body.revision, [item.model_dump() for item in body.intervals]
    )


class FrameInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    interval_ms: Literal[100] = 100
    width: int = Field(default=1280, ge=64, le=3840)


@app.post("/api/assets/{asset_id}/frames", response_model=JobOutput)
def generate_frames(asset_id: str, body: FrameInput):
    return services.submit_job(asset_id, "frames", body.model_dump())


@app.post("/api/assets/{asset_id}/preview", response_model=JobOutput)
def prepare_preview(asset_id: str):
    return services.submit_job(asset_id, "preview")


@app.get("/api/assets/{asset_id}/frames", response_model=list[FrameSetOutput])
def frames(asset_id: str):
    asset = asset_row(asset_id)
    return [frame_sets.summary(group, asset["hash"]) for group in services.frame_groups(asset_id)]


@app.get("/api/frame-groups", response_model=list[FrameSetOutput])
def all_frame_groups():
    return [
        frame_sets.summary(group, asset["hash"])
        for asset in services.list_assets()
        for group in services.frame_groups(asset["id"])
        if group.get("mode") == "full_video"
    ]


@app.get("/api/assets/{asset_id}/frames/{group_id}", response_model=FramePageOutput)
def frame_page(
    asset_id: str,
    group_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(24, ge=1, le=100),
):
    return frame_sets.page(asset_id, group_id, page, page_size)


@app.get("/api/assets/{asset_id}/frames/{group_id}/{filename}")
def frame_file(asset_id: str, group_id: str, filename: str):
    _, filenames = frame_sets.manifest(asset_id, group_id)
    if filename not in filenames:
        raise FileNotFoundError("Frame not found.")
    return FileResponse(WORK / "frames" / asset_id / group_id / filename)


class VrsConvertInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audio: bool = True
    eye_gaze: bool = False  # draw the gaze point onto the video
    hands: bool = False  # draw both hands' landmarks onto the video
    width: Literal[1920, 1280, 960, 640] | None = None  # None keeps the RGB resolution
    output_dir: str | None = None


class VrsConvertByPathInput(VrsConvertInput):
    source_path: str


@app.get("/api/vrs", response_model=list[VrsFileOutput])
def vrs_files():
    return vrs_export.listing()


@app.post("/api/vrs/convert", response_model=JobOutput)
def vrs_convert_by_path(body: VrsConvertByPathInput):
    payload = body.model_dump()
    source = payload.pop("source_path")
    return vrs_export.submit(source, payload)


@app.post("/api/vrs/{name}/convert", response_model=JobOutput)
def vrs_convert(name: str, body: VrsConvertInput):
    return vrs_export.submit(name, body.model_dump())


class VlmInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["slide", "two_stage", "coarse_tiles", "coarse_p1"] = "slide"
    model: str = Field(default="qwen3-vl-plus", min_length=1, max_length=200)
    garment: Literal["", "G1", "G2", "G3", "G4", "G5"] = ""
    step_ms: Literal[500, 1000, 2000] = 500
    context_ms: Literal[0, 1000, 2000, 4000] = 2000
    width: int = Field(default=640, ge=128, le=1280)
    workers: int = Field(default=8, ge=1, le=16)
    prompt_id: str | None = None  # None: the newest version in prompts/
    reasoning: Literal["off", "low", "medium"] = "off"


class BatchAssetInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_id: str
    garment: Literal["G1", "G2", "G3", "G4", "G5"]


class BatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(default="", max_length=120)
    assets: list[BatchAssetInput] = Field(min_length=1, max_length=100)
    settings: VlmInput


@app.post("/api/vlm/batches", response_model=VlmBatchOutput)
def batch_create(body: BatchInput):
    return vlm_batches.create(
        body.name, [item.model_dump() for item in body.assets], body.settings.model_dump()
    )


@app.get("/api/vlm/batches", response_model=list[VlmBatchOutput])
def batch_list(asset_id: str | None = None):
    return vlm_batches.listing(asset_id)


@app.get("/api/vlm/batches/{batch_id}", response_model=VlmBatchOutput)
def batch_get(batch_id: str):
    return vlm_batches.get(batch_id)


@app.delete("/api/vlm/batches/{batch_id}")
def batch_delete(batch_id: str):
    vlm_batches.delete(batch_id)
    return {"deleted": 1}


@app.get("/api/vlm/config", response_model=VlmConfigOutput)
def vlm_config():
    return vlm.config()


@app.get("/api/prompts", response_model=list[PromptSummary])
def prompt_list():
    return prompts.listing()


@app.get("/api/prompts/{prompt_id}", response_model=PromptOutput)
def prompt_detail(prompt_id: str):
    return prompts.get(prompt_id)


class PromptText(BaseModel):
    model_config = ConfigDict(extra="forbid")
    context: str = Field(max_length=4000)
    phases: str = Field(max_length=8000)
    guidance: str = Field(max_length=4000)


class PromptInput(PromptText):
    based_on: str
    name: str = Field(min_length=1, max_length=120)
    note: str = Field(default="", max_length=1000)


@app.post("/api/prompts/preview", response_model=PromptPreview)
def prompt_preview(body: PromptText):
    return prompts.preview(body.model_dump())


@app.post("/api/prompts", response_model=PromptOutput)
def prompt_create(body: PromptInput):
    return prompts.create(body.model_dump())


class VlmPromptPreviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["slide", "two_stage"] = "two_stage"
    prompt_id: str | None = None
    garment: str = ""
    step_ms: Literal[500, 1000, 2000] = 1000
    context_ms: Literal[0, 1000, 2000, 4000] = 2000


@app.post("/api/assets/{asset_id}/vlm/preview-prompt")
def preview_vlm_prompt(asset_id: str, body: VlmPromptPreviewInput):
    asset = asset_row(asset_id)
    duration_ms = float((asset.get("info") or {}).get("duration_ms") or 60000)
    prompt = prompts.get(body.prompt_id or prompts.latest())
    garment = body.garment or "<garment>"
    if body.mode == "two_stage":
        step_ms = vlm.coarse_step_ms(duration_ms)
        radius_s = round(vlm.boundary_radius_ms(step_ms) / 1000, 1)
        coarse_count = max(1, len(range(0, max(1, int(duration_ms)), step_ms)))
        duration_s = duration_ms / 1000
        approx_s = round(duration_s / 2, 1)
        w0_s = max(0.0, round(approx_s - radius_s, 1))
        w1_s = min(round(duration_s, 1), round(approx_s + radius_s, 1))
        boundary_n = max(1, round((w1_s - w0_s) / 0.1) + 1)
        stages = [
            {
                "key": "coarse",
                "title": "Stage 1 · Global overview",
                "meta": (
                    f"{duration_s:.1f} s · {coarse_count} frames · every {step_ms / 1000:g} s"
                ),
                "text": prompts.render_coarse(
                    prompt,
                    garment=garment,
                    duration_s=duration_s,
                    n=coarse_count,
                    step=step_ms / 1000,
                ),
            },
            {
                "key": "boundary",
                "title": "Stage 2 · Boundary refinement (example)",
                "meta": (
                    f"0.1 s step · ±{radius_s:g} s around each transition "
                    f"(example P3 → P4 near t={approx_s:.1f} s)"
                ),
                "text": prompts.render_boundary(
                    prompt,
                    garment=garment,
                    from_label="P3",
                    to_label="P4",
                    approx_s=approx_s,
                    w0_s=w0_s,
                    w1_s=w1_s,
                    n=boundary_n,
                ),
            },
        ]
    else:
        n_frames = 1 + 2 * (body.context_ms // body.step_ms)
        step_s = body.step_ms / 1000
        target_s = round(min(12.3, duration_ms / 2000), 2)
        stages = [
            {
                "key": "slide",
                "title": "Sliding window",
                "meta": (
                    f"{n_frames} frames · every {step_s:g} s · "
                    f"example target t={target_s:.2f} s"
                ),
                "text": prompts.render(
                    prompt,
                    garment=garment,
                    n=n_frames,
                    step=step_s,
                    target=target_s,
                ),
            }
        ]
    return {
        "mode": body.mode,
        "prompt_id": prompt["id"],
        "prompt_name": prompt["name"],
        "prompt_hash": prompt["hash"],
        "garment": body.garment,
        "stages": stages,
    }


@app.post("/api/assets/{asset_id}/vlm", response_model=JobOutput)
def start_vlm(asset_id: str, body: VlmInput):
    vlm.require_route(body.model)
    settings = body.model_dump()
    settings["prompt_id"] = prompts.get(body.prompt_id or prompts.latest())["id"]
    return services.submit_job(asset_id, "vlm", settings)


@app.get("/api/vlm/runs", response_model=list[VlmRunListItem])
def vlm_all_runs():
    return vlm.all_runs(services.list_assets())


class VlmRunDeleteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    runs: list[str] = Field(min_length=1, max_length=500)


@app.post("/api/vlm/runs/delete")
def vlm_delete_runs(body: VlmRunDeleteInput):
    return {"deleted": vlm.delete_runs(body.runs)}


@app.get("/api/vlm/export")
def vlm_export(
    format: Literal["csv", "json"],
    run: list[str] | None = Query(None),
    batch_id: str | None = None,
):
    """`run`: repeated "<asset_id>/<run_id>"; omitted exports every saved run."""
    if batch_id:
        if run:
            raise ValueError("Choose a batch task or individual runs, not both.")
        batch = vlm_batches.get(batch_id)
        run = [
            f"{child['asset_id']}/{child['run_id']}"
            for child in batch["children"]
            if child["run_id"]
        ]
        if not run:
            raise ValueError("This batch task has no saved results to export.")
    content, name, media_type = vlm_exports.package(
        vlm_exports.build(run), format, batch=bool(batch_id)
    )
    # Video names may be non-ASCII: send an ASCII fallback plus the exact UTF-8 name.
    fallback = name.encode("ascii", "replace").decode().replace("?", "_").replace('"', "_")
    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name)}"
            ),
            "Cache-Control": "no-store",
        },
    )


@app.get("/api/assets/{asset_id}/vlm", response_model=list[VlmRunSummary])
def vlm_runs(asset_id: str):
    asset_row(asset_id)
    return vlm.runs(asset_id)


@app.get("/api/assets/{asset_id}/vlm/{run_id}", response_model=VlmRunOutput)
def vlm_run(asset_id: str, run_id: str):
    asset_row(asset_id)
    return vlm.get(asset_id, run_id)


@app.delete("/api/assets/{asset_id}/vlm/{run_id}")
def vlm_delete_run(asset_id: str, run_id: str):
    asset_row(asset_id)
    vlm.delete(asset_id, run_id)
    return {"deleted": 1}


@app.get("/api/jobs/{job_id}", response_model=JobOutput)
def job_status(job_id: str):
    with engine.connect() as connection:
        job = connection.execute(select(jobs).where(jobs.c.id == job_id)).mappings().first()
        if job is None:
            raise FileNotFoundError("Processing job not found.")
        return dict(job)


@app.post("/api/jobs/{job_id}/cancel", response_model=JobOutput)
def cancel_job(job_id: str):
    return services.cancel_job(job_id)


@app.get("/api/assets/{asset_id}/jobs", response_model=list[JobOutput])
def asset_jobs(asset_id: str):
    asset_row(asset_id)
    with engine.connect() as connection:
        return [
            dict(row)
            for row in connection.execute(
                select(jobs).where(jobs.c.asset_id == asset_id).order_by(jobs.c.created_at.desc())
            ).mappings()
        ]


@app.get("/api/openapi.json")
def schema():
    return app.openapi()


dist = ROOT / "app" / "frontend" / "dist"
if dist.exists():
    app.mount("/static", StaticFiles(directory=dist / "static"), name="static")

    @app.get("/{path:path}")
    def frontend(path: str):
        candidate = (dist / path).resolve()
        if candidate.is_relative_to(dist) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(dist / "index.html")
