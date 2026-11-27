"""Own worker lifecycles; Qt reads immutable snapshots via a GUI timer."""
import json
import logging
from logging.handlers import RotatingFileHandler, QueueHandler, QueueListener
from pathlib import Path
import queue
import threading
import time

from .network.packet_logger import PacketLogger
from .network.udp_server import UdpServer
from .network.can_server import CanServer
from .simulator.virtual_drive import VirtualDrive
from .simulator.simulation_clock import SimulationClock


class Runtime:
    def __init__(self, cfg):
        self.cfg = cfg
        self.drive = VirtualDrive(cfg)
        self.packets = PacketLogger(cfg.integer("LOGGING", "PACKET_HISTORY"))
        self.server = UdpServer(cfg, self.drive, self.packets)
        self.can_server = CanServer(cfg, self.drive, self.packets)
        self.clock = SimulationClock(1 / cfg.number("SIMULATION", "UPDATE_RATE_HZ"), cfg.number("SIMULATION", "SIMULATION_SPEED"))
        self.clock_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = None
        self.created = time.monotonic()
        self.simulation_error = ""

    def start(self):
        if self.thread and self.thread.is_alive():
            raise RuntimeError("Simulator already running")
        try:
            self.server.start()
            self.can_server.start()
        except (ValueError, OSError, RuntimeError):
            self.server.stop()
            self.can_server.stop()
            raise
        self.drive.set_connected(True)
        self.stop_event.clear()
        self.simulation_error = ""
        self.thread = threading.Thread(target=self._simulate, name="DriveSimulation", daemon=False)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.server.stop()
        self.can_server.stop()
        if self.thread:
            self.thread.join(timeout=2)
            if self.thread.is_alive():
                raise RuntimeError("Simulation thread failed to stop")
        self.drive.set_connected(False)

    def set_speed(self, value):
        if not .1 <= value <= 10:
            raise ValueError("Speed must be 0.1..10")
        with self.clock_lock:
            self.clock.speed = value

    def pause(self, value):
        with self.clock_lock:
            self.clock.paused = value

    def _simulate(self):
        previous = time.monotonic()
        next_feedback = previous
        try:
            while not self.stop_event.is_set():
                now = time.monotonic()
                with self.clock_lock:
                    steps = self.clock.advance(now - previous)
                previous = now
                if not self.server.snapshot()["thread_alive"]:
                    raise RuntimeError("UDP worker is no longer running")
                if self.can_server.enabled and not self.can_server.snapshot()["thread_alive"]:
                    raise RuntimeError("CAN worker is no longer running: " + self.can_server.snapshot()["error"])
                for _ in range(steps):
                    self.drive.step(self.clock.step_seconds)
                if now >= next_feedback and self.cfg.flag("TELEMETRY", "ENABLED"):
                    self.drive.sample_feedback()
                    logging.getLogger("telemetry").info(json.dumps(self.drive.snapshot(), default=int))
                    next_feedback = now + 1 / self.cfg.number("TELEMETRY", "UPDATE_RATE_HZ")
                self.stop_event.wait(min(.01, self.clock.step_seconds))
        except Exception as exc:
            self.simulation_error = str(exc)
            logging.getLogger(__name__).exception("Simulation worker failed")
            self.server.stop()
            self.can_server.stop()
            self.drive.set_connected(False)

    def diagnostics(self):
        can = {"can_" + key: value for key, value in self.can_server.snapshot().items()}
        return self.server.snapshot() | can | {"uptime_s": time.monotonic() - self.created,
            "simulation_thread_alive": bool(self.thread and self.thread.is_alive()), "simulation_error": self.simulation_error,
            "discarded_wall_seconds": self.clock.discarded_wall_seconds}


class LoggingSession:
    def __init__(self, cfg):
        directory = Path(cfg.text("LOGGING", "LOG_DIRECTORY"))
        if not directory.is_absolute():
            directory = cfg.path.parent.parent / directory
        directory.mkdir(parents=True, exist_ok=True)
        self.queue = queue.Queue(maxsize=4096)
        self.dropped = 0
        owner = self

        class BoundedHandler(QueueHandler):
            def enqueue(self, record):
                try:
                    self.queue.put_nowait(record)
                except queue.Full:
                    owner.dropped += 1

        self.handler = BoundedHandler(self.queue)
        self.handlers = []
        for name, enabled in (("application", True), ("packets", cfg.flag("LOGGING", "SAVE_PACKET_LOG")),
                              ("telemetry", cfg.flag("LOGGING", "SAVE_TELEMETRY"))):
            if not enabled:
                continue
            handler = RotatingFileHandler(directory / f"{name}.log", maxBytes=cfg.integer("LOGGING", "MAX_BYTES"),
                                          backupCount=cfg.integer("LOGGING", "BACKUP_COUNT"), encoding="utf-8")
            if name == "application":
                handler.addFilter(lambda record: record.name not in ("packets", "telemetry"))
            else:
                handler.addFilter(lambda record, expected=name: record.name == expected)
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
            self.handlers.append(handler)
        self.listener = QueueListener(self.queue, *self.handlers)
        logging.getLogger().setLevel(cfg.text("GENERAL", "LOG_LEVEL"))
        logging.getLogger().addHandler(self.handler)
        self.listener.start()

    def close(self):
        logging.getLogger().removeHandler(self.handler)
        # Workers have stopped; drain before inserting QueueListener's sentinel.
        self.queue.join()
        self.listener.stop()
        for handler in self.handlers:
            handler.close()
