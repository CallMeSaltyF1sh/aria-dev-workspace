import hashlib
import json
import os
import tempfile
import threading
import uuid
from pathlib import Path

from sqlalchemy import (
    JSON,
    Column,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    event,
    select,
)

ROOT = Path(os.environ.get("WORKSPACE_ROOT", Path(__file__).resolve().parents[3])).resolve()
DATA = ROOT / "data"
VRS = ROOT / "vrs"
WORK = ROOT / "workspace"
FOLDERS_FILE = WORK / "folders.json"
DATA.mkdir(exist_ok=True, parents=True)
VRS.mkdir(exist_ok=True, parents=True)
WORK.mkdir(exist_ok=True, parents=True)
LOCK = threading.RLock()
engine = create_engine(f"sqlite:///{WORK / 'app.db'}", connect_args={"check_same_thread": False})


@event.listens_for(engine, "connect")
def sqlite_options(connection, _):
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA busy_timeout=5000")


metadata = MetaData()
assets = Table(
    "assets",
    metadata,
    Column("id", String, primary_key=True),
    Column("path", String, unique=True, nullable=False),
    Column("fingerprint", String),
    Column("hash", String),
    Column("device", String),
    Column("info", JSON, nullable=False),
    Column("study", JSON, nullable=False),
    Column("missing", Integer, default=0),
)
jobs = Table(
    "jobs",
    metadata,
    Column("id", String, primary_key=True),
    Column("asset_id", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("key", String, nullable=False),
    Column("status", String, nullable=False),
    Column("result", JSON),
    Column("error", String),
    Column("created_at", String),
    Column("progress", JSON),
    Column("started_at", String),
    Column("finished_at", String),
    Column("seconds", Float),
)


def default_folders() -> list[dict]:
    return [
        {"id": "data", "name": "data", "path": str(DATA)},
        {"id": "vrs", "name": "vrs", "path": str(VRS)},
    ]


def _load_folders() -> list[dict]:
    if not FOLDERS_FILE.exists():
        return default_folders()
    data = read_json(FOLDERS_FILE)
    if not isinstance(data, list):
        return default_folders()
    return [
        {"id": str(item["id"]), "name": str(item["name"]), "path": str(item["path"])}
        for item in data
        if isinstance(item, dict) and item.get("id") and item.get("path")
    ]


def _save_folders(items: list[dict]):
    atomic_json(
        FOLDERS_FILE,
        [{"id": item["id"], "name": item["name"], "path": item["path"]} for item in items],
    )


def list_folders() -> list[dict]:
    with LOCK:
        items = _load_folders()
    return [{**item, "exists": Path(item["path"]).is_dir()} for item in items]


def normalize_folder_path(raw_path: str) -> Path:
    text = (raw_path or "").strip()
    if not text:
        raise ValueError("Enter a folder path.")
    candidate = Path(text).expanduser()
    if not candidate.is_absolute():
        candidate = ROOT / candidate
    if any(part == ".." for part in candidate.parts):
        candidate = candidate.resolve()
    else:
        candidate = candidate.resolve()
    return candidate


def add_folder(raw_path: str, name: str | None = None) -> dict:
    resolved = normalize_folder_path(raw_path)
    if not resolved.exists() or not resolved.is_dir():
        raise ValueError(f"Folder does not exist on disk: {resolved}")
    with LOCK:
        items = _load_folders()
        if any(Path(item["path"]).resolve() == resolved for item in items):
            raise ValueError("This folder is already added to Data Library.")
        label = (name or "").strip() or resolved.name or str(resolved)
        entry = {"id": uuid.uuid4().hex[:10], "name": label, "path": str(resolved)}
        items.append(entry)
        _save_folders(items)
    return {**entry, "exists": True}


def ensure_folder_mounted(target_dir: Path) -> dict:
    resolved = target_dir.resolve()
    with LOCK:
        items = _load_folders()
        for item in items:
            folder_path = Path(item["path"]).resolve()
            if resolved == folder_path or resolved.is_relative_to(folder_path):
                return {**item, "exists": folder_path.is_dir()}
        entry = {
            "id": uuid.uuid4().hex[:10],
            "name": resolved.name or str(resolved),
            "path": str(resolved),
        }
        items.append(entry)
        _save_folders(items)
    return {**entry, "exists": resolved.is_dir()}


def rename_folder(folder_id: str, new_name: str) -> dict:
    label = (new_name or "").strip()
    if not label:
        raise ValueError("Folder name cannot be empty.")
    with LOCK:
        items = _load_folders()
        for item in items:
            if item["id"] == folder_id:
                item["name"] = label
                _save_folders(items)
                return {**item, "exists": Path(item["path"]).is_dir()}
    raise FileNotFoundError("Folder not found.")


def remove_folder(folder_id: str) -> None:
    with LOCK:
        items = _load_folders()
        remaining = [item for item in items if item["id"] != folder_id]
        if len(remaining) == len(items):
            raise FileNotFoundError("Folder not found.")
        _save_folders(remaining)


def resolve_folder_for_path(file_path: Path, folders: list[dict] | None = None) -> dict | None:
    resolved = file_path.resolve()
    candidates = folders if folders is not None else list_folders()
    best = None
    best_len = -1
    for folder in candidates:
        root = Path(folder["path"]).resolve()
        if resolved == root or resolved.is_relative_to(root):
            length = len(root.parts)
            if length > best_len:
                best = folder
                best_len = length
    return best


def is_in_mounted_folders(file_path: Path, folders: list[dict] | None = None) -> bool:
    return resolve_folder_for_path(file_path, folders) is not None


def source_path(relative: str, *, exists=False) -> Path:
    candidate = Path(relative)
    if candidate.is_absolute():
        if any(part in {"..", "."} for part in candidate.parts):
            raise ValueError("Invalid absolute path.")
        if candidate.is_symlink():
            raise ValueError("Symbolic links cannot be managed.")
        resolved = candidate.resolve()
        mounted = is_in_mounted_folders(resolved) or resolved.is_relative_to(DATA)
        if exists:
            if not mounted or not resolved.exists():
                raise FileNotFoundError("Source file is missing or its folder was removed.")
        return resolved
    raw = DATA / relative
    # Resolve each component before any file operation and reject all symlinks.
    if any(part in {"..", "."} for part in candidate.parts):
        raise ValueError("Choose a path inside data/.")
    if not raw.resolve().is_relative_to(DATA):
        raise ValueError("Path must stay inside data/.")
    if raw == DATA:
        return DATA
    if any(part.is_symlink() for part in [raw, *raw.parents] if part != DATA.parent):
        raise ValueError("Symbolic links cannot be managed.")
    if exists and not raw.exists():
        raise FileNotFoundError("Source file is missing. Scan to refresh.")
    return raw


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def atomic_json(path: Path, value):
    atomic_bytes(path, json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"))


def atomic_bytes(path: Path, value: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_json(path: Path):
    return json.loads(path.read_text())


def asset_row(asset_id):
    with engine.connect() as connection:
        row = connection.execute(select(assets).where(assets.c.id == asset_id)).mappings().first()
        if row is None:
            raise FileNotFoundError("Recording not found.")
        return dict(row)


def draft_path(asset_id):
    return WORK / "annotations" / asset_id / "draft.json"
