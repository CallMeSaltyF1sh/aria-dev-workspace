import pytest
from sqlalchemy import select, update

from devworkspace import study_metadata
from devworkspace.storage import assets, engine


@pytest.mark.parametrize("garment", range(1, 6))
@pytest.mark.parametrize("nv", [False, True])
def test_exact_filename_rules(garment, nv):
    name = f"P12_0{garment}_{'NV_' if nv else ''}20200115_003014.mp4"
    assert study_metadata.infer(name) == {
        "participant": "P12",
        "trial": "003014",
        "garment": f"G{garment}",
        "condition": "without vision" if nv else "with vision",
    }


@pytest.mark.parametrize(
    "name",
    [
        "P12_01_20200115_15091.mp4",
        "P12_01_20200115_1234560.mp4",
        "P5_01_20200115_123456.mp4",
        "P005_01_20200115_123456.mp4",
        "P12_06_20200115_123456.mp4",
        "P12_1_20200115_123456.mp4",
        "P12_01_NV_20260230_123456.mp4",
        "P12_01_20200115_123456_overlay.mp4",
        "prefix_P12_01_20200115_123456.mp4",
        "P12_01_nv_20200115_123456.mp4",
    ],
)
def test_nonmatching_filenames_are_not_inferred(name):
    assert study_metadata.infer(name) == {}


def test_scan_defaults_detail_backfill_and_manual_edits(client, video):
    video.rename(video.with_name("P12_01_NV_20200115_123456.mp4"))
    asset = client.post("/api/scan").json()["assets"][0]
    expected = {
        "participant": "P12",
        "trial": "123456",
        "garment": "G1",
        "condition": "without vision",
    }
    assert asset["study"] == expected
    # Unchanged file fast path must backfill older records too.
    with engine.begin() as connection:
        connection.execute(update(assets).where(assets.c.id == asset["id"]).values(study={}))
    assert client.post("/api/scan").json()["assets"][0]["study"] == expected
    # Detail navigation backfills without rescanning or changing files.
    with engine.begin() as connection:
        connection.execute(
            update(assets)
            .where(assets.c.id == asset["id"])
            .values(study={"participant": "P99", "split": "test"})
        )
    detail = client.get("/api/assets/" + asset["id"]).json()
    assert detail["study"] == {**expected, "participant": "P99", "split": "test"}
    with engine.connect() as connection:
        assert (
            connection.execute(
                select(assets.c.study).where(assets.c.id == asset["id"])
            ).scalar_one()
            == detail["study"]
        )
    edited = {**detail["study"], "garment": "G5", "condition": "with vision", "trial": "999999"}
    saved = client.put("/api/assets/" + asset["id"] + "/study", json=edited)
    assert saved.status_code == 200, saved.text
    assert client.post("/api/scan").json()["assets"][0]["study"]["garment"] == "G5"
    reopened = client.get("/api/assets/" + asset["id"]).json()["study"]
    assert all(reopened[key] == value for key, value in edited.items())


def test_inference_preserves_legacy_metadata_and_unrelated_fields():
    existing = {"garment": "shirt", "condition": "sighted", "overlay": "clean"}
    result = study_metadata.fill_missing("/some/folder/P00_05_20261209_000001.mp4", existing)
    assert result == {**existing, "participant": "P00", "trial": "000001"}
    assert existing == {"garment": "shirt", "condition": "sighted", "overlay": "clean"}


def test_adding_folder_infers_metadata(client, video, tmp_path):
    import shutil

    folder = tmp_path / "recordings"
    folder.mkdir()
    shutil.copy(video, folder / "P12_04_20200115_000123.mp4")
    response = client.post(
        "/api/folders", json={"path": str(folder), "name": "Synthetic recordings"}
    )
    assert response.status_code == 200, response.text
    asset = next(
        a for a in response.json()["assets"] if a["path"].endswith("P12_04_20200115_000123.mp4")
    )
    assert asset["study"] == {
        "participant": "P12",
        "trial": "000123",
        "garment": "G4",
        "condition": "with vision",
    }
