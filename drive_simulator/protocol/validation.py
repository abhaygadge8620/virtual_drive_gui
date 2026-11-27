import struct


class ProtocolError(ValueError):
    """Malformed datagram: drop, never mutate drive state."""


class RequestRejected(ValueError):
    def __init__(self, message: str, exception_code: int = 2):
        super().__init__(message)
        self.exception_code = exception_code


def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc


def append_crc(payload: bytes) -> bytes:
    return payload + struct.pack("<H", crc16_modbus(payload))


def validate_frame(frame: bytes) -> None:
    if not 4 <= len(frame) <= 256:
        raise ProtocolError(f"Invalid RTU length {len(frame)}; expected 4..256 bytes")
    if crc16_modbus(frame[:-2]) != int.from_bytes(frame[-2:], "little"):
        raise ProtocolError("CRC mismatch")


def signed16(value: int) -> int:
    return value - 65536 if value & 0x8000 else value


def scaled_pair(value: float, scale: int = 100) -> tuple[int, int]:
    raw = int(round(value * scale))
    if not -32768 <= raw <= 32767:
        raise ValueError("Scaled value does not fit signed 16-bit source representation")
    return raw & 0xFFFF, 0xFFFF if raw < 0 else 0
