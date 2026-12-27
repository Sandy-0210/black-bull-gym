"""Put a file on this Mac's clipboard so staff can paste it into a chat with Cmd+V.

Only meaningful when the API runs on the same computer as the browser."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path


def copy_file(data: bytes, filename: str) -> bool:
    if sys.platform != "darwin":
        return False
    folder = Path(tempfile.gettempdir()) / "blackbull-bills"
    try:
        folder.mkdir(mode=0o700, exist_ok=True)
        path = folder / re.sub(r"[^A-Za-z0-9._-]", "_", filename)
        path.write_bytes(data)
        # The path is passed as an argument, never spliced into the script.
        subprocess.run(["osascript", "-e", "on run argv", "-e", "set the clipboard to (POSIX file (item 1 of argv))",
                        "-e", "end run", str(path)], check=True, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return True
