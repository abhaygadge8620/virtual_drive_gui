from dataclasses import dataclass
import struct

from .validation import ProtocolError, validate_frame


@dataclass(frozen=True)
class Request:
    unit: int
    function: int
    address: int = 0
    count: int = 0
    values: tuple[int, ...] = ()


def parse_request(frame: bytes) -> Request:
    validate_frame(frame)
    unit, function = frame[:2]
    if not 1 <= unit <= 247:
        raise ProtocolError("Invalid unit; broadcast is unsupported")
    if function not in (3, 4, 6, 16):
        return Request(unit, function)
    if function in (3, 4, 6):
        if len(frame) != 8:
            raise ProtocolError("FC03/04/06 request must be exactly 8 bytes")
        address, value = struct.unpack(">HH", frame[2:6])
        if function == 6:
            return Request(unit, function, address, 1, (value,))
        if not 1 <= value <= 125 or address + value > 65536:
            raise ProtocolError("Invalid read count/address range")
        return Request(unit, function, address, value)
    if len(frame) < 9:
        raise ProtocolError("FC10 request is truncated")
    address, count, byte_count = struct.unpack(">HHB", frame[2:7])
    if not 1 <= count <= 123 or address + count > 65536:
        raise ProtocolError("Invalid write count/address range")
    if byte_count != count * 2 or len(frame) != 9 + byte_count:
        raise ProtocolError("FC10 byte count/length mismatch")
    values = struct.unpack(f">{count}H", frame[7:-2])
    return Request(unit, function, address, count, values)
