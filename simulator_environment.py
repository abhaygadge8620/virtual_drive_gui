"""Locate the simulator's Python environment without third-party imports."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def environment_path():
    override = os.environ.get("DRIVE_SIM_VENV")
    if override:
        return Path(override).expanduser().resolve()
    return ROOT / ".venv" if os.name == "nt" else Path.home() / "drive-sim-venv"


def environment_python():
    directory = environment_path()
    return directory / "Scripts" / "python.exe" if os.name == "nt" else directory / "bin" / "python"
