"""CAN-over-UDP endpoint for a C-side software CAN transport; no hardware SDK."""
from dataclasses import asdict
import heapq
import ipaddress
import logging
import random
import socket
import threading
import time

from .adapter_manager import validate_bind
from .udp_server import Statistics
from ..protocol.can import decode_frame, encode_frame, command_name
from ..protocol.validation import ProtocolError, RequestRejected

log = logging.getLogger(__name__)


class CanServer:
    def __init__(self, cfg, drive, packets):
        self.cfg, self.drive, self.packets = cfg, drive, packets
        self.enabled = cfg.flag("CAN", "ENABLED")
        self.local = (cfg.text("CAN", "LOCAL_IP"), cfg.integer("CAN", "LOCAL_PORT"))
        self.peer = (cfg.text("CAN", "PEER_IP"), cfg.integer("CAN", "PEER_PORT"))
        self.lock = threading.Lock()
        self.stats = Statistics(state="Stopped" if self.enabled else "Disabled")
        self.last_reply = None
        self.stop_event = threading.Event()
        self.thread = None
        self.sock = None
        self.random = random.Random(cfg.integer("SIMULATION", "RANDOM_SEED") + 2)

    def start(self):
        if not self.enabled:
            return
        if self.thread and self.thread.is_alive():
            raise RuntimeError("CAN responder is already running")
        validate_bind(self.local[0])
        if ipaddress.IPv4Address(self.local[0]).is_loopback and not ipaddress.IPv4Address(self.peer[0]).is_loopback:
            raise ValueError("Loopback CAN responder requires a loopback peer")
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(self.local)
            sock.settimeout(.02)
        except OSError as exc:
            sock.close()
            with self.lock:
                self.stats.state = "Bind failed"
                self.stats.error = str(exc)
                self.stats.socket_errors += 1
            raise
        self.sock = sock
        self.stop_event.clear()
        with self.lock:
            self.stats = Statistics(state="Listening")
            self.last_reply = None
        self.thread = threading.Thread(target=self._run, name="DriveCAN", daemon=False)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=2)
            if self.thread.is_alive():
                raise RuntimeError("CAN thread failed to stop")

    def snapshot(self):
        with self.lock:
            result = asdict(self.stats)
            last_reply = self.last_reply
        result["enabled"] = self.enabled
        result["thread_alive"] = bool(self.thread and self.thread.is_alive())
        result["peer_fresh"] = (result["thread_alive"] and last_reply is not None and
                                (time.monotonic() - last_reply) * 1000 <= self.cfg.number("CAN", "FRESHNESS_TIMEOUT_MS"))
        result["link_state"] = ("Disabled" if not self.enabled else "Error" if result["error"] else
                                "Stopped" if not result["thread_alive"] else "UP" if result["peer_fresh"] else
                                "Stale" if last_reply is not None else "Waiting for polls")
        return result

    def _record(self, direction, packet, peer, name, validation, decoded=""):
        source, destination = (peer, self.local) if direction == "RX" else (self.local, peer)
        self.packets.record(direction, source, destination, packet, name, validation, decoded, protocol="CAN/UDP")

    def _run(self):
        pending = []
        sequence = 0
        capacity = self.cfg.integer("NETWORK", "MAX_PENDING")
        try:
            while not self.stop_event.is_set():
                while pending and pending[0][0] <= time.monotonic() and not self.stop_event.is_set():
                    _, _, reply, peer, valid = heapq.heappop(pending)
                    self.sock.sendto(reply, peer)
                    self._record("TX", reply, peer, "CAN POSITION 0x201", "VALID" if valid else "SYNTHETIC_CORRUPTION")
                    with self.lock:
                        self.stats.transmitted += 1
                        self.stats.last_tx = time.time()
                        if valid:
                            self.last_reply = time.monotonic()
                with self.lock:
                    self.stats.pending = len(pending)
                timeout = max(.001, min(.02, pending[0][0] - time.monotonic())) if pending else .02
                self.sock.settimeout(timeout)
                try:
                    packet, peer = self.sock.recvfrom(65535)
                except socket.timeout:
                    continue
                started = time.perf_counter()
                with self.lock:
                    self.stats.received += 1
                    self.stats.last_rx = time.time()
                    self.stats.last_peer = f"{peer[0]}:{peer[1]}"
                if peer != self.peer:
                    self._record("RX", packet, peer, "CAN", "SOURCE_REJECTED")
                    with self.lock:
                        self.stats.source_rejected += 1
                        self.stats.dropped += 1
                    continue
                try:
                    frame = decode_frame(packet)
                except ProtocolError as exc:
                    self._record("RX", packet, peer, "CAN", f"INVALID: {exc}")
                    with self.lock:
                        self.stats.invalid += 1
                        self.stats.dropped += 1
                    continue
                name = command_name(frame)
                with self.drive.lock:
                    injection = self.drive.injection
                    loss = injection.enabled and (injection.communication_timeout or self.random.random() * 100 < injection.packet_loss_percent)
                    if loss or (frame.remote and len(pending) >= capacity):
                        self._record("RX", packet, peer, name, "DROPPED")
                        with self.lock:
                            self.stats.dropped += 1
                        continue
                    try:
                        response = self.drive.handle_can(frame)
                    except RequestRejected as exc:
                        self._record("RX", packet, peer, name, f"REJECTED: {exc}")
                        with self.lock:
                            self.stats.rejected += 1
                        continue
                    self._record("RX", packet, peer, name, "VALID", repr(frame))
                    if response is not None:
                        reply = encode_frame(response)
                        valid = not (injection.enabled and injection.invalid_length)
                        if not valid:
                            reply = reply[:-1]
                        delay = self.cfg.number("SIMULATION", "RESPONSE_DELAY_MS") + (injection.latency_ms if injection.enabled else 0)
                        sequence += 1
                        heapq.heappush(pending, (time.monotonic() + delay / 1000, sequence, reply, peer, valid))
                with self.lock:
                    self.stats.last_valid_rx = time.time()
                    self.stats.processing_count += 1
                    self.stats.processing_seconds += time.perf_counter() - started
        except Exception as exc:
            log.exception("CAN worker stopped unexpectedly")
            with self.lock:
                self.stats.socket_errors += 1
                self.stats.error = str(exc)
        finally:
            self.sock.close()
            with self.lock:
                self.stats.dropped += len(pending)
                self.stats.pending = 0
                self.stats.state = "Error" if self.stats.error else "Stopped"
