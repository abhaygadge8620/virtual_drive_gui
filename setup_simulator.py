"""Install only the Python simulator dependencies in an isolated environment."""
import subprocess
import sys
import venv

from simulator_environment import ROOT, environment_path, environment_python


def main():
    if sys.version_info < (3, 11):
        print("Python 3.11 or newer is required.", file=sys.stderr)
        return 1
    python = environment_python()
    try:
        if not python.is_file():
            venv.EnvBuilder(with_pip=True).create(environment_path())
        subprocess.run([str(python), "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")], check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        return 1
    print(f"Setup complete: {environment_path()}\nRun python3 run_simulator.py (python on Windows).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
