"""VRS → MP4 with a simulated provider; the real-recording check is done by hand."""

import json
import subprocess
import time
import wave
from types import SimpleNamespace

import numpy as np

from devworkspace import media, services, vrs_export
from devworkspace.storage import DATA, VRS, WORK

BASE = 5_000_000_000
RGB = [BASE, BASE + 100_000_000, BASE + 200_000_000, BASE + 300_000_000]
RATE, CHANNELS, BLOCK = 8000, 8, 400
# Audio starts 50 ms before the first RGB frame; the export must trim that part.
AUDIO_START = BASE - 50_000_000
GAZE = [BASE + 10_000_000, BASE + 150_000_000]
HANDS = [BASE + 20_000_000, BASE + 180_000_000]


class Provider:
    labels = {"mic": "mic", "eyegaze": "gaze", "handtracking": "hands"}

    def get_stream_id_from_label(self, label):
        return self.labels.get(label)

    def get_num_data(self, stream):
        return {"rgb": 4, "mic": 8, "gaze": 2, "hands": 2}[stream]

    def get_timestamps_ns(self, stream, *_):
        return {"rgb": RGB, "gaze": GAZE, "hands": HANDS}[stream]

    def get_image_data_by_index(self, *_):
        return SimpleNamespace(to_numpy_array=lambda: np.zeros((960, 1280, 3), np.uint8)), None

    def get_audio_configuration(self, _):
        return SimpleNamespace(sample_rate=RATE, num_channels=CHANNELS)

    def get_audio_data_by_index(self, _, index):
        start = AUDIO_START + index * 50_000_000
        stamps = [start + n * 125_000 for n in range(BLOCK)]
        # Channels hold 0..7 times 100, so the mono mix of every sample is 350.
        data = [channel * 100 for _ in range(BLOCK) for channel in range(CHANNELS)]
        return SimpleNamespace(data=data), SimpleNamespace(capture_timestamps_ns=stamps)

    def get_eye_gaze_data_by_index(self, _, index):
        return SimpleNamespace(
            yaw=0.1 * index,
            pitch=-0.2,
            depth=0.5,
            combined_gaze_valid=True,
            spatial_gaze_point_in_cpf=[0.0, -0.1, 0.5],
            spatial_gaze_point_valid=True,
            vergence=SimpleNamespace(left_blink=False, right_blink=index == 1),
        )

    def get_hand_pose_data_by_index(self, _, index):
        hand = SimpleNamespace(
            confidence=0.9,
            get_wrist_position_device=lambda: [1.0, 2.0, 3.0],
            get_palm_position_device=lambda: [4.0, 5.0, 6.0],
            landmark_positions_device=[[0.01 * n, 0.0, 0.0] for n in range(21)],
        )
        return SimpleNamespace(left_hand=None if index == 0 else hand, right_hand=hand)


def project(points, from_cpf=False):
    """Stand-in for the RGB calibration: gaze lands in the centre, landmark n at x=100+10n."""
    if from_cpf:
        return [(640.0, 480.0)]
    return [(100.0 + 10 * n, 800.0) for n in range(len(points))]


def vrs_file(monkeypatch, name="session.vrs"):
    monkeypatch.setattr(vrs_export, "vrs_provider", lambda _: (Provider(), "rgb"))
    monkeypatch.setattr(vrs_export, "projector", lambda _: project)
    (VRS / name).write_bytes(b"simulated provider input")
    return name


def finish(client, name, settings):
    response = client.post(f"/api/vrs/{name}/convert", json=settings)
    assert response.status_code == 200, response.text
    job = response.json()
    for _ in range(600):
        job = client.get(f"/api/jobs/{job['id']}").json()
        if job["status"] not in {"queued", "running"}:
            return job
        time.sleep(0.05)
    raise AssertionError("Conversion did not finish.")


def first_frame(video, width, height):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(video), "-frames:v", "1"]
        + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True,
        check=True,
    ).stdout
    return np.frombuffer(raw, np.uint8).reshape(height, width, 3).astype(int)


def test_vrs_converts_into_data_with_audio_overlays_and_resolution(client, monkeypatch):
    name = vrs_file(monkeypatch)
    settings = {"audio": True, "eye_gaze": True, "hands": True, "width": 640}
    job = finish(client, name, settings)
    assert job["status"] == "completed", job["error"]
    manifest = job["result"]
    assert manifest["mp4"] == "session.mp4"
    assert manifest["time_zero_device_ns"] == BASE
    assert (manifest["details"]["width"], manifest["details"]["height"]) == (640, 480)

    video = DATA / "session.mp4"
    streams = json.loads(
        subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(video)],
            capture_output=True,
            check=True,
        ).stdout
    )["streams"]
    assert sorted(s["codec_type"] for s in streams) == ["audio", "video"]
    picture = next(s for s in streams if s["codec_type"] == "video")
    assert (picture["width"], picture["height"]) == (640, 480)
    assert media.mp4_times(str(video), "check") == [0, 100, 200, 300]
    audio = next(s for s in streams if s["codec_type"] == "audio")
    assert abs(float(audio["duration"]) - 0.3) < 0.1

    # Projected pixels are scaled with the frame: gaze (640, 480) -> (320, 240).
    frame = first_frame(video, 640, 480)
    red, green, blue = frame[240, 320]
    assert red > 150 and red > green + 60 and red > blue + 60
    # The first hand sample tracks only the right hand (blue); its wrist, landmark 5,
    # is drawn at (150, 800) -> (75, 400). The left hand (green) is untracked.
    red, green, blue = frame[400, 75]
    assert blue > 150 and blue > red + 60
    greenish = (frame[..., 1] > frame[..., 0] + 60) & (frame[..., 1] > frame[..., 2] + 30)
    assert not greenish.any()

    # The MP4 is in Data Library, ready to annotate.
    library = client.get("/api/library").json()["assets"]
    assert [a["path"] for a in library] == ["session.mp4"]
    [listed] = client.get("/api/vrs").json()
    assert listed["mp4_exists"] and listed["mp4_asset_id"] == library[0]["id"]
    assert listed["export"]["settings"] == settings
    assert listed["job"]["status"] == "completed"
    assert (WORK / "exports" / "session" / "manifest.json").exists()

    # Never overwrite an MP4 that may already be annotated.
    again = client.post(f"/api/vrs/{name}/convert", json={})
    assert again.status_code == 409 and "already exists" in again.json()["detail"]


def test_audio_mix_is_placed_from_first_rgb_frame(tmp_path):
    output = tmp_path / "audio.wav"
    vrs_export.audio_wav(Provider(), BASE, 300, output)
    with wave.open(str(output)) as file:
        assert file.getframerate() == RATE and file.getnchannels() == 1
        samples = np.frombuffer(file.readframes(file.getnframes()), "<i2")
    # 300 ms at 8 kHz; the 50 ms recorded before the first RGB frame is dropped.
    assert len(samples) == 2400 and (samples == 350).all()


def test_vrs_plain_video_keeps_resolution_and_missing_stream_fails(client, monkeypatch):
    name = vrs_file(monkeypatch)
    job = finish(client, name, {"audio": False, "eye_gaze": False, "hands": False})
    assert job["status"] == "completed", job["error"]
    assert job["result"]["settings"]["width"] is None
    assert (job["result"]["details"]["width"], job["result"]["details"]["height"]) == (1280, 960)
    assert first_frame(DATA / "session.mp4", 1280, 960).max() < 30
    other = vrs_file(monkeypatch, "other.vrs")
    monkeypatch.setattr(Provider, "labels", {})
    job = finish(client, other, {"audio": False, "eye_gaze": True, "hands": False})
    assert job["status"] == "failed" and "no eyegaze data" in job["error"]
    assert not (DATA / "other.mp4").exists()


def test_vrs_names_are_checked_and_library_is_mp4_only(client, video):
    assert client.post("/api/vrs/missing.vrs/convert", json={}).status_code == 404
    assert client.post("/api/vrs/notes.txt/convert", json={}).status_code == 400
    assert client.post("/api/vrs/x.vrs/convert", json={"width": 1000}).status_code == 422
    assert client.post("/api/vrs/..%2Fdata%2Fx.vrs/convert", json={}).status_code in {400, 404}
    (DATA / "stray.vrs").write_bytes(b"not for annotation")
    services.scan()
    assert [a["path"] for a in services.list_assets()] == ["sample.mp4"]
    response = client.post("/api/import", files={"file": ("x.vrs", b"vrs")}, data={"directory": ""})
    assert response.status_code == 400


def test_vrs_video_keeps_last_frame_and_avoids_sub_microsecond_drift(tmp_path):
    stamps = [BASE + i * 99_992_500 for i in range(30)]

    class DriftProvider:
        def get_image_data_by_index(self, _, index):
            frame = np.zeros((64, 64, 3), np.uint8)
            frame[10:30, index : index + 20, :] = 200
            return SimpleNamespace(to_numpy_array=lambda: frame), None

    output, _ = vrs_export.video(
        DriftProvider(),
        "rgb",
        stamps,
        tmp_path,
        None,
        {"audio": False, "eye_gaze": False, "hands": False, "width": None},
        lambda *_: None,
    )
    decoded = media.mp4_times(str(output), "drift-check")
    expected = [(s - stamps[0]) / 1e6 for s in stamps]
    assert len(decoded) == len(expected) == 30
    assert max(abs(a - b) for a, b in zip(decoded, expected)) < 0.002
