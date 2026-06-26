import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent
UI_SCRIPT = PROJECT_DIR / "local_storyboard_ui.py"
URL = "http://127.0.0.1:7861"


def server_is_running() -> bool:
    try:
        with urllib.request.urlopen(f"{URL}/api/videos", timeout=1.5) as response:
            return response.status == 200
    except Exception:
        return False


def pythonw_path() -> str:
    exe = Path(sys.executable)
    candidate = exe.with_name("pythonw.exe")
    if candidate.exists():
        return str(candidate)
    return str(exe)


def main() -> None:
    if not server_is_running():
        subprocess.Popen(
            [pythonw_path(), str(UI_SCRIPT)],
            cwd=str(PROJECT_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0,
        )
        for _ in range(20):
            if server_is_running():
                break
            time.sleep(0.25)

    if sys.platform.startswith("win"):
        os.startfile(URL)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(
            [pythonw_path(), "-m", "webbrowser", URL],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


if __name__ == "__main__":
    main()
