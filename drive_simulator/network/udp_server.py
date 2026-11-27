"""Single-owner nonblocking UDP worker with bounded delayed-response heap."""
from dataclasses import dataclass, asdict
import heapq
import ipaddress
import logging
import random
import socket
import threading
import time

from ..protocol.parser import parse_request
from ..protocol.encoder import exception_response
from ..protocol.decoder import decode_response
from ..protocol.commands import command_name
from ..protocol.validation import ProtocolError, RequestRejected
from .adapter_manager import validate_bind

log = logging.getLogger(__name__)


@dataclass
class Statistics:
    received: int = 0
    transmitted: int = 0
    invalid: int = 0
    rejected: int = 0
    dropped: int = 0
    source_rejected: int = 0
    socket_errors: int = 0
    processing_count: int = 0
    processing_seconds: float = 0
    last_rx: float | None = None
    last_tx: float | None = None
    last_valid_rx: float | None = None
    last_peer: str = ""
    error: str = ""
    state: str = "Stopped"
    pending: int = 0


class UdpServer:
    def __init__(self, cfg, drive, packets):
        self.cfg, self.drive, self.packets = cfg, drive, packets
        self.stop_event = threading.Event()
        self.thread = None
        self.sock = None
        self.stats = Statistics()
        self.lock = threading.Lock()
        self.random = random.Random(cfg.integer("SIMULATION", "RANDOM_SEED") + 1)
        self.local = (cfg.text("NETWORK", "LOCAL_IP"), cfg.integer("NETWORK", "LOCAL_PORT"))
        self.peer = (cfg.text("NETWORK", "PEER_IP"), cfg.integer("NETWORK", "PEER_PORT"))

    def start(self):
        if self.thread and self.thread.is_alive():
            raise RuntimeError("UDP server is already running")
        validate_bind(self.local[0], self.cfg.text("NETWORK", "ADAPTER_NAME"))
        if ipaddress.IPv4Address(self.local[0]).is_loopback and not ipaddress.IPv4Address(self.peer[0]).is_loopback:
            raise ValueError("Loopback responder requires a loopback peer")
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # Windows must not permit two responders to share the same endpoint.
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(self.local)
            sock.settimeout(self.cfg.number("NETWORK", "SOCKET_TIMEOUT_MS") / 1000)
        except OSError as exc:
            sock.close()
            with self.lock:
                self.stats.state = "Bind failed"
                self.stats.error = str(exc)
                self.stats.socket_errors += 1
            raise
        self.sock = sock
        self.local = sock.getsockname()
        self.stop_event.clear()
        with self.lock:
            self.stats = Statistics(state="Listening")
        self.thread = threading.Thread(target=self._run, name="DriveUDP", daemon=False)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=2)
            if self.thread.is_alive():
                raise RuntimeError("UDP thread failed to stop")

    def snapshot(self):
        with self.lock:
            result = asdict(self.stats)
        result["thread_alive"] = bool(self.thread and self.thread.is_alive())
        result["average_processing_ms"] = result["processing_seconds"] * 1000 / max(1, result["processing_count"])
        last = result["last_valid_rx"]
        result["peer_fresh"] = result["thread_alive"] and last is not None and (time.time() - last) * 1000 <= self.cfg.number("NETWORK", "FRESHNESS_TIMEOUT_MS")
        return result

    def _record_rx(self, data, peer, command, validation, decoded=""):
        self.packets.record("RX", peer, self.local, data, command, validation, decoded)

    def _run(self):
        pending = []
        sequence = 0
        capacity = self.cfg.integer("NETWORK", "MAX_PENDING")
        try:
            while not self.stop_event.is_set():
                now = time.monotonic()
                while pending and pending[0][0] <= now and not self.stop_event.is_set():
                    _, _, frame, peer, command, decoded, validation = heapq.heappop(pending)
                    self.sock.sendto(frame, peer)
                    self.packets.record("TX", self.local, peer, frame, command, validation, decoded)
                    with self.lock:
                        self.stats.transmitted += 1
                        self.stats.last_tx = time.time()
                with self.lock:
                    self.stats.pending = len(pending)
                timeout = self.cfg.number("NETWORK", "SOCKET_TIMEOUT_MS") / 1000
                if pending:
                    timeout = max(.001, min(timeout, pending[0][0] - time.monotonic()))
                self.sock.settimeout(timeout)
                try:
                    data, peer = self.sock.recvfrom(65535)
                except socket.timeout:
                    continue
                started = time.perf_counter()
                sequence += 1
                with self.lock:
                    self.stats.received += 1
                    self.stats.last_rx = time.time()
                    self.stats.last_peer = f"{peer[0]}:{peer[1]}"
                if peer != self.peer:
                    self._record_rx(data, peer, "UNKNOWN", "SOURCE_REJECTED")
                    with self.lock:
                        self.stats.source_rejected += 1
                        self.stats.dropped += 1
                    continue
                try:
                    request = parse_request(data)
                except ProtocolError as exc:
                    self._record_rx(data, peer, "UNKNOWN", f"INVALID: {exc}")
                    with self.lock:
                        self.stats.invalid += 1
                        self.stats.dropped += 1
                    continue
                name = command_name(request.function, request.address, self.cfg.integer("PROTOCOL", "DEGREE_MOVE_REGISTER"))
                if request.unit != self.cfg.integer("PROTOCOL", "UNIT_ID"):
                    self._record_rx(data, peer, name, "WRONG_UNIT", repr(request))
                    with self.lock:
                        self.stats.dropped += 1
                    continue
                with self.drive.lock:
                    injection = self.drive.injection
                    loss = injection.enabled and (injection.communication_timeout or self.random.random() * 100 < injection.packet_loss_percent)
                    if loss or len(pending) >= capacity:
                        self._record_rx(data, peer, name, "DROPPED", repr(request))
                        with self.lock:
                            self.stats.dropped += 1
                        continue
                    self._record_rx(data, peer, name, "VALID", repr(request))
                    try:
                        response = self.drive.handle(request)
                    except RequestRejected as exc:
                        response = exception_response(request, exc.exception_code)
                        with self.lock:
                            self.stats.rejected += 1
                    decoded = repr(decode_response(response, request))
                    delay = (injection.latency_ms if injection.enabled else 0) + self.cfg.number("SIMULATION", "RESPONSE_DELAY_MS")
                    modified = injection.corrupt(response)
                # The command is applied on receipt; delay models response latency.
                heapq.heappush(pending, (time.monotonic() + delay / 1000, sequence, modified, peer, name, decoded,
                                        "SYNTHETIC_CORRUPTION" if modified != response else "VALID"))
                with self.lock:
                    self.stats.last_valid_rx = time.time()
                    self.stats.processing_count += 1
                    self.stats.processing_seconds += time.perf_counter() - started
        except Exception as exc:
            log.exception("UDP worker stopped unexpectedly")
            with self.lock:
                self.stats.socket_errors += 1
                self.stats.error = str(exc)
        finally:
            self.sock.close()
            with self.lock:
                self.stats.dropped += len(pending)
                self.stats.pending = 0
                self.stats.state = "Error" if self.stats.error else "Stopped"
