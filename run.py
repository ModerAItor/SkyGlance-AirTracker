"""One-step launcher: sets up a virtual environment, then starts Skyglance.

Extra arguments go to `skyglance serve`, for example: python run.py --demo
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
STAMP = VENV / ".installed"


def main() -> int:
    if sys.version_info < (3, 10):  # noqa: UP036 (runs before install)
        print("Skyglance needs Python 3.10 or newer.")
        return 1
    project = ROOT / "pyproject.toml"
    try:
        if not STAMP.exists() or STAMP.stat().st_mtime < project.stat().st_mtime:
            print("First run: installing (needs internet, may take a minute)...")
            subprocess.check_call([sys.executable, "-m", "venv", str(VENV)])
            subprocess.check_call([str(PYTHON), "-m", "pip", "install", "-q", "-e", str(ROOT)])
            STAMP.touch()
        command = [str(PYTHON), "-m", "skyglance", "serve", "--open", *sys.argv[1:]]
        return subprocess.call(command, cwd=ROOT)
    except subprocess.CalledProcessError:
        print("Setup failed. See the messages above.")
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
