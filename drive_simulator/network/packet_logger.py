from collections import deque
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import csv
import logging
import threading


@dataclass(frozen=True)
class Packet:
    sequence: int
    timestamp: str
    direction: str
    source_ip: str
    source_port: int
    destination_ip: str
    destination_port: int
    protocol: str
    length: int
    command: str
    validation: str
    hex_data: str
    decoded: str


class PacketLogger:
    def __init__(self, capacity=2000):
        self.lock = threading.Lock()
        self.packets = deque(maxlen=capacity)
        self.sequence = 0

    def record(self, direction, source, destination, data, command, validation, decoded="", protocol="UDP/RTU"):
        with self.lock:
            self.sequence += 1
            packet = Packet(self.sequence, datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                            direction, *source, *destination, protocol, len(data), command, validation,
                            data[:256].hex(" ") + (" … [oversized datagram truncated for display]" if len(data) > 256 else ""), decoded)
            self.packets.append(packet)
        logging.getLogger("packets").info("%s", asdict(packet))
        return packet

    def since(self, sequence):
        with self.lock:
            return [packet for packet in self.packets if packet.sequence > sequence]

    @staticmethod
    def export_csv(path, packets):
        with open(path, "w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(Packet.__dataclass_fields__))
            writer.writeheader()
            writer.writerows(asdict(packet) for packet in packets)
