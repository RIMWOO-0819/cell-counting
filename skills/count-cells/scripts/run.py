"""Bootstrap the bundled counting engine without putting dependencies in the plugin cache."""

import importlib.util
import os
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[3]
dependencies = ("cv2", "numpy", "PIL", "scipy", "xlsxwriter")
if any(importlib.util.find_spec(name) is None for name in dependencies):
    if sys.version_info[:2] not in {(3, 11), (3, 12)}:
        raise SystemExit("Use Python 3.11 or 3.12 for first-time dependency setup.")
    runtime = Path.home()/".cache"/"cell-counting"/f"python-{sys.version_info.major}.{sys.version_info.minor}"
    python = runtime/("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if python.resolve() == Path(sys.executable).resolve():
        raise SystemExit("Runtime dependencies are incomplete; reinstall the runtime before retrying.")
    if not python.exists():
        subprocess.run([sys.executable, "-m", "venv", str(runtime)], check=True, stdout=sys.stderr)
    check = subprocess.run([str(python), "-c", "import cv2,numpy,PIL,scipy,xlsxwriter"], capture_output=True)
    if check.returncode:
        subprocess.run([str(python), "-m", "pip", "install", "--only-binary=:all:", "-r", str(root/"requirements.lock")], check=True, stdout=sys.stderr)
    raise SystemExit(subprocess.call([str(python), str(Path(__file__).resolve()), *sys.argv[1:]]))

sys.path.insert(0, str(root/"src"))
from cell_counting.chat import main

main()
