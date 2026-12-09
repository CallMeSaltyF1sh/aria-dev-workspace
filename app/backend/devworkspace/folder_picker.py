"""Native folder selection used by the Data Library and VRS export dialogs."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

PROMPT = "Select a folder for Data Library"

MACOS_SCRIPT = [
    "osascript",
    "-e",
    f'POSIX path of (choose folder with prompt "{PROMPT}")',
]

WINDOWS_SCRIPT = r"""
Add-Type -AssemblyName System.Windows.Forms
$dialog = New-Object System.Windows.Forms.FolderBrowserDialog
$dialog.Description = 'Select a folder for Data Library'
$dialog.ShowNewFolderButton = $false
$target = $env:DEVWORKSPACE_PICK_FILE
if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
    [System.IO.File]::WriteAllText($target, $dialog.SelectedPath, (New-Object System.Text.UTF8Encoding($false)))
} else {
    [System.IO.File]::WriteAllText($target, '', (New-Object System.Text.UTF8Encoding($false)))
}
"""


def pick_folder():
    """Return the selected absolute path, or None when the dialog is cancelled."""
    if sys.platform == "darwin":
        return _pick_macos()
    if sys.platform == "win32":
        return _pick_windows()
    raise ValueError(
        "Native folder picker is only available on macOS and Windows. Enter a path manually."
    )


def _pick_macos():
    result = subprocess.run(MACOS_SCRIPT, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        if "-128" in result.stderr:
            return None
        raise ValueError(result.stderr.strip() or "Could not open folder picker.")
    return result.stdout.strip().rstrip("/") or "/"


def _pick_windows():
    # The dialog runs through PowerShell because uvicorn worker threads cannot host
    # Tk reliably. The result goes through a UTF-8 file so non-ASCII paths survive
    # the console code page.
    with tempfile.TemporaryDirectory() as directory:
        script = Path(directory) / "pick_folder.ps1"
        script.write_text(WINDOWS_SCRIPT, encoding="utf-8")
        result_file = Path(directory) / "picked.txt"
        environment = {**os.environ, "DEVWORKSPACE_PICK_FILE": str(result_file)}
        completed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-STA",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
            ],
            capture_output=True,
            text=True,
            timeout=300,
            env=environment,
        )
        if completed.returncode != 0:
            raise ValueError(completed.stderr.strip() or "Could not open folder picker.")
        if not result_file.exists():
            raise ValueError("Could not open folder picker.")
        return result_file.read_text(encoding="utf-8-sig").strip() or None
