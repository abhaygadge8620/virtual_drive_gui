"""Run with python -m drive_simulator.main or python drive_simulator/main.py."""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import math
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from drive_simulator.config import Settings, DEFAULT_PATH


def configure_gui_platform():
    """Use XWayland on WSLg so Qt can move the GUI between monitors."""
    if (os.environ.get("WSL_DISTRO_NAME") and os.environ.get("DISPLAY")
            and os.environ.get("WAYLAND_DISPLAY")):
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Software-only virtual drive responder")
    parser.add_argument("--config", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--headless", action="store_true", help="Run the responder without Qt")
    parser.add_argument("--duration", type=float, default=0, help="Headless duration in seconds; 0 runs until Ctrl+C")
    parser.add_argument("--smoke-test", action="store_true", help="Open Qt offscreen, render all tabs, save screenshots, then exit")
    args = parser.parse_args(argv)
    if not math.isfinite(args.duration) or args.duration < 0:
        parser.error("--duration must be a finite nonnegative number")
    if not args.headless and not args.smoke_test:
        configure_gui_platform()
    try:
        from drive_simulator.runtime import Runtime, LoggingSession
        if not args.headless:
            import PyQt6.QtWidgets
            import pyqtgraph
    except ModuleNotFoundError as exc:
        print(f"Missing Python dependency: {exc.name}.\n"
              "From the project folder, run python3 run_simulator.py to use the installed environment.\n"
              "For a new installation, run python3 setup_simulator.py first. Use python on Windows.", file=sys.stderr)
        return 2
    try:
        cfg = Settings(args.config)
        logs = LoggingSession(cfg)
    except (ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 2
    try:
        if args.headless:
            runtime = Runtime(cfg)
            try:
                runtime.start()
                print(f"SIL listening on {runtime.server.local}; peer {runtime.server.peer}", flush=True)
                if runtime.can_server.enabled:
                    print(f"CAN/UDP listening on {runtime.can_server.local}; peer {runtime.can_server.peer}", flush=True)
                started = time.monotonic()
                while not args.duration or time.monotonic() - started < args.duration:
                    if runtime.simulation_error or runtime.server.snapshot()["error"] or runtime.can_server.snapshot()["error"]:
                        raise RuntimeError(runtime.simulation_error or runtime.server.snapshot()["error"] or runtime.can_server.snapshot()["error"])
                    time.sleep(.05)
            except KeyboardInterrupt:
                pass
            finally:
                runtime.stop()
            return 0
        if args.smoke_test:
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtCore import QTimer
        from drive_simulator.gui.main_window import MainWindow
        app = QApplication(sys.argv[:1])
        app.setApplicationName(cfg.text("GENERAL", "SIMULATOR_NAME"))
        window = MainWindow(cfg, logs)
        window.show()
        if args.smoke_test:
            output = Path(__file__).resolve().parent.parent / "docs" / "screenshots"
            output.mkdir(parents=True, exist_ok=True)
            def capture(index=0):
                if index == window.tabs.count():
                    window.close()
                    app.quit()
                    return
                window.tabs.setCurrentIndex(index)
                window.refresh()
                app.processEvents()
                window.grab().save(str(output / f"{index + 1:02d}.png"))
                QTimer.singleShot(100, lambda: capture(index + 1))
            QTimer.singleShot(1000, capture)
        return app.exec()
    except (ValueError, OSError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        logs.close()


if __name__ == "__main__":
    raise SystemExit(main())
