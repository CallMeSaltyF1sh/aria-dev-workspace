import shutil
import time

from devworkspace import vrs_export
from tests.test_vrs_export import Provider, project


def test_custom_mounted_folders_read_rename_and_safe_remove(client, video, tmp_path):
    external = tmp_path / "external_mp4s"
    sub = external / "session_a"
    sub.mkdir(parents=True)
    clip = sub / "trial_01.mp4"
    shutil.copyfile(video, clip)

    # Mount the external folder with a custom label.
    res = client.post("/api/folders", json={"path": str(external), "name": "External Trials"})
    assert res.status_code == 200, res.text
    lib = res.json()
    mounted = next(f for f in lib["folders"] if f["name"] == "External Trials")
    assert mounted["path"] == str(external.resolve())
    assert mounted["exists"] is True

    # Adding the same path twice fails.
    dup = client.post("/api/folders", json={"path": str(external)})
    assert dup.status_code == 400

    # Asset from external folder is scanned, readable, and tagged with folder_id & display_path.
    ext_asset = next(a for a in lib["assets"] if a["folder_id"] == mounted["id"])
    assert ext_asset["display_path"] == "session_a/trial_01.mp4"
    media_resp = client.get(
        f"/api/assets/{ext_asset['id']}/media", headers={"Range": "bytes=0-31"}
    )
    assert media_resp.status_code == 206
    assert len(media_resp.content) == 32

    # Rename only changes the label, not the folder on disk.
    renamed = client.patch(f"/api/folders/{mounted['id']}", json={"name": "Trial Drive"})
    assert renamed.status_code == 200
    assert any(f["id"] == mounted["id"] and f["name"] == "Trial Drive" for f in renamed.json()["folders"])
    assert external.is_dir()

    # Removing the folder does NOT delete files on disk.
    removed = client.delete(f"/api/folders/{mounted['id']}")
    assert removed.status_code == 200
    assert clip.exists()
    assert not any(f["id"] == mounted["id"] for f in removed.json()["folders"])
    assert not any(a["id"] == ext_asset["id"] for a in removed.json()["assets"])


def test_custom_vrs_folder_and_custom_output_dir(client, monkeypatch, tmp_path):
    monkeypatch.setattr(vrs_export, "vrs_provider", lambda _: (Provider(), "rgb"))
    monkeypatch.setattr(vrs_export, "projector", lambda _: project)

    vrs_dir = tmp_path / "raw_vrs" / "nested"
    vrs_dir.mkdir(parents=True)
    vrs_file = vrs_dir / "capture_01.vrs"
    vrs_file.write_bytes(b"simulated vrs")

    out_dir = tmp_path / "converted_mp4s"

    # Mount the VRS folder (MP4 output folder is NOT mounted yet).
    assert client.post("/api/folders", json={"path": str(tmp_path / "raw_vrs")}).status_code == 200

    listed = client.get("/api/vrs").json()
    assert len(listed) == 1
    item = listed[0]
    assert item["name"] == "capture_01.vrs"
    assert item["relative_path"] == "nested/capture_01.vrs"
    assert item["path"] == str(vrs_file.resolve())
    assert item["mp4_exists"] is False

    # Convert to a separate custom output directory.
    resp = client.post(
        "/api/vrs/convert",
        json={
            "source_path": item["path"],
            "output_dir": str(out_dir),
            "audio": False,
            "eye_gaze": False,
            "hands": False,
        },
    )
    assert resp.status_code == 200, resp.text
    job = resp.json()
    for _ in range(600):
        job = client.get(f"/api/jobs/{job['id']}").json()
        if job["status"] not in {"queued", "running"}:
            break
        time.sleep(0.05)
    assert job["status"] == "completed", job.get("error")

    expected_mp4 = out_dir / "capture_01.mp4"
    assert expected_mp4.exists()

    # Output folder is auto-mounted and MP4 appears in library.
    lib = client.get("/api/library").json()
    assert any(f["path"] == str(out_dir.resolve()) for f in lib["folders"])
    mp4_asset = next(a for a in lib["assets"] if a["path"] == str(expected_mp4.resolve()))
    assert mp4_asset["display_path"] == "capture_01.mp4"

    # VRS listing reflects the converted MP4.
    [updated] = client.get("/api/vrs").json()
    assert updated["mp4_exists"] is True
    assert updated["mp4_asset_id"] == mp4_asset["id"]


def test_move_to_target_handles_cross_device_exdev(monkeypatch, tmp_path):
    import errno
    import os

    src = tmp_path / "src.mp4"
    dst_dir = tmp_path / "external"
    dst_dir.mkdir()
    dst = dst_dir / "dst.mp4"
    src.write_bytes(b"mp4-bytes")

    real_replace = os.replace
    calls = []

    def fake_replace(a, b):
        calls.append((str(a), str(b)))
        if str(a) == str(src):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        return real_replace(a, b)

    monkeypatch.setattr(os, "replace", fake_replace)
    vrs_export._move_to_target(src, dst)

    assert not src.exists()
    assert dst.read_bytes() == b"mp4-bytes"
    assert list(dst_dir.iterdir()) == [dst]
    assert len(calls) == 2

