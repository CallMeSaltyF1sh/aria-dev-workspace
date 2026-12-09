import subprocess
from pathlib import Path

import pytest

from devworkspace import folder_picker


def test_windows_picker_returns_non_ascii_path(monkeypatch):
    captured = {}

    def fake_run(args, **kwargs):
        captured["args"] = args
        Path(kwargs["env"]["DEVWORKSPACE_PICK_FILE"]).write_text(
            r"D:\KTH生存指南\trials", encoding="utf-8"
        )
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(folder_picker.subprocess, "run", fake_run)

    assert folder_picker._pick_windows() == r"D:\KTH生存指南\trials"
    assert "-STA" in captured["args"]


def test_windows_picker_cancel_returns_none(monkeypatch):
    def fake_run(args, **kwargs):
        Path(kwargs["env"]["DEVWORKSPACE_PICK_FILE"]).write_text("", encoding="utf-8")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(folder_picker.subprocess, "run", fake_run)

    assert folder_picker._pick_windows() is None


def test_picker_rejects_unsupported_platform(monkeypatch):
    monkeypatch.setattr(folder_picker.sys, "platform", "linux")

    with pytest.raises(ValueError, match="macOS and Windows"):
        folder_picker.pick_folder()
