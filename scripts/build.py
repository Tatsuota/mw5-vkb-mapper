"""Build the standalone, windowed MW5-VKB-Mapper.exe with PyInstaller.

Non-interactive: run head-less as ``.venv\Scripts\python.exe scripts\build.py``
(or via scripts\build_exe.bat, which just calls this). Produces:

    MW5-VKB-Mapper.exe   -- one-file, windowed (no console), icon embedded

Equivalent to running scripts\run.bat (from source) but frozen for double-click
use with no Python required on the target machine.
"""

from __future__ import annotations

import os
import subprocess
import sys

# This script lives in <app root>/scripts/, so its ROOT is the parent dir.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = ROOT
EXE = os.path.join(DIST, "MW5-VKB-Mapper.exe")


def main() -> int:
    python = sys.executable

    print("Installing build tools...")
    subprocess.run([python, "-m", "pip", "install", "--quiet", "--upgrade", "pyinstaller"],
                   cwd=ROOT, check=True)

    print("Building standalone executable...")
    cmd = [
        python, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed",
        "--name", "MW5-VKB-Mapper",
        "--icon", os.path.join("mw5_vkb_mapper", "assets", "icon.ico"),
        "--add-data", "mw5_vkb_mapper/assets;mw5_vkb_mapper/assets",
        "--distpath", DIST,
        os.path.join("scripts", "run_app.py"),
    ]
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0 or not os.path.isfile(EXE):
        print("Build failed. See the messages above.", file=sys.stderr)
        return 1

    print(f"\nDone. Standalone app: {EXE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
