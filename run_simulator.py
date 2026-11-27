"""Run the simulator with its installed dependencies on Windows or Linux/WSL."""
import os
import subprocess
import sys

from simulator_environment import ROOT, environment_python


def main():
    python = environment_python()
    if not python.is_file():
        print(f"Simulator environment not found: {python}\n"
              "Run python3 setup_simulator.py first (python on Windows).", file=sys.stderr)
        return 1
    command = [str(python), "-m", "drive_simulator.main", *sys.argv[1:]]
    if os.name == "nt":
        return subprocess.call(command, cwd=ROOT)
    os.chdir(ROOT)
    os.execv(str(python), command)


if __name__ == "__main__":
    raise SystemExit(main())
