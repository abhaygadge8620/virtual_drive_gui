"""Package the Python simulator only; preserve the supplied source archive."""
from pathlib import Path
import hashlib
import json
import zipfile

ROOT = Path(__file__).resolve().parents[2]


def main():
    output = ROOT / "Virtual_Drive_Simulator.zip"
    files = [ROOT / name for name in (
        "README.md", "CAN_PROTOCOL.md", "requirements.txt", "run_simulator.py", "setup_simulator.py", "simulator_environment.py",
    )]
    # Include only runtime files, never C artifacts, tests, tools, logs or source inputs.
    package = ROOT / "drive_simulator"
    for path in package.rglob("*"):
        if not path.is_file() or any(part in {"tests", "tools", "__pycache__"} for part in path.relative_to(package).parts):
            continue
        if path.suffix in {".py", ".ini", ".json"} or path.name == "requirements.txt":
            files.append(path)
    files = sorted(files)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in files:
            archive.write(path, path.relative_to(ROOT).as_posix())
    with zipfile.ZipFile(output) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("Delivery ZIP integrity check failed")
    result = {
        "archive": output.name,
        "bytes": output.stat().st_size,
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "files": [p.relative_to(ROOT).as_posix() for p in files],
        "excluded": ["original source", "C executables/libraries/build tools", "test/demo applications",
                     "tests", "development tools", "historical reports", "environments", "logs", "caches"],
    }
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "delivery-manifest.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Created {output.name}: {len(files)} files, {output.stat().st_size:,} bytes; ZIP integrity PASS")


if __name__ == "__main__":
    main()
