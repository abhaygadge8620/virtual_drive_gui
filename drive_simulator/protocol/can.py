"""Classic CAN frames and the command layout emitted by the supplied drive_can.c.

Software UDP transport: one 16-byte little-endian Linux-style can_frame per
datagram. This transport is a simulator contract, not a hardware UDP protocol.
"""
from dataclasses import dataclass
import math
import struct

from .validation import ProtocolError, RequestRejected

RTR_FLAG = 0x40000000
COMMAND_ID = 0x001
POSITION_ID = 0x201
COUNTS_PER_DEGREE = 4096 / 2.25
WIRE = struct.Struct("<IB3B8s")
COMMAND_NAMES = {12: "RESET_CAN_REGISTERS", 21: "DISABLE", 22: "ENABLE",
                 23: "RESET", 24: "HALT", 25: "ABRUPT_STOP", 39: "ESTOP",
                 40: "MOVE_DEG", 41: "ANGULAR_PROFILE"}


@dataclass(frozen=True)
class CanFrame:
    can_id: int
    data: bytes = b""
    remote: bool = False
    dlc: int = 8


def encode_frame(frame: CanFrame) -> bytes:
    if not 0 <= frame.can_id <= 0x7FF or not 0 <= frame.dlc <= 8:
        raise ProtocolError("Only standard classic CAN IDs and DLC 0..8 are supported")
    if (frame.remote and frame.data) or (not frame.remote and len(frame.data) != frame.dlc):
        raise ProtocolError("CAN data length does not match frame type/DLC")
    return WIRE.pack(frame.can_id | (RTR_FLAG if frame.remote else 0), frame.dlc,
                     0, 0, 0, frame.data.ljust(8, b"\0"))


def decode_frame(packet: bytes) -> CanFrame:
    if len(packet) != WIRE.size:
        raise ProtocolError("CAN UDP datagram must be exactly 16 bytes")
    identifier, dlc, pad1, pad2, pad3, data = WIRE.unpack(packet)
    if identifier & ~(0x7FF | RTR_FLAG) or dlc > 8:
        raise ProtocolError("Extended/error CAN frames and DLC above 8 are unsupported")
    remote = bool(identifier & RTR_FLAG)
    if pad1 or pad2 or pad3 or any(data[0 if remote else dlc:]):
        raise ProtocolError("CAN reserved bytes and unused data must be zero")
    return CanFrame(identifier & 0x7FF, b"" if remote else data[:dlc], remote, dlc)


def command_name(frame: CanFrame) -> str:
    if frame.remote:
        return f"CAN RTR 0x{frame.can_id:03X}"
    if frame.can_id == COMMAND_ID and len(frame.data) == 8:
        name = COMMAND_NAMES.get(frame.data[3], f"UNKNOWN_{frame.data[3]}")
        return f"CAN {name} axis={frame.data[2]}"
    return f"CAN ID 0x{frame.can_id:03X}"


def parse_command(frame: CanFrame):
    if frame.remote or frame.can_id != COMMAND_ID or frame.dlc != 8 or len(frame.data) != 8:
        raise RequestRejected("Expected standard CAN command ID 0x001 with 8 data bytes")
    data = frame.data
    if data[2] not in (0, 1):
        raise RequestRejected("CAN axis must be 0=TILT or 1=PAN", 3)
    code = data[3]
    if code not in COMMAND_NAMES:
        raise RequestRejected(f"Unsupported CAN command {code}")
    if code == 40:
        if data[4:6] != b"\0\0":
            raise RequestRejected("CAN move reserved bytes must be zero", 3)
        value = int.from_bytes(data[:2] + data[6:8], "big", signed=True) / 100
    elif code == 41:
        if data[:2] != b"\0\0":
            raise RequestRejected("CAN profile reserved bytes must be zero", 3)
        value = (int.from_bytes(data[6:8], "big") / 1000, int.from_bytes(data[4:6], "big") / 100)
        if not all(v > 0 for v in value):
            raise RequestRejected("CAN velocity and acceleration must be nonzero", 3)
    else:
        if any(data[:2] + data[4:]):
            raise RequestRejected("Basic CAN commands require zero command data", 3)
        value = None
    return data[2] + 1, code, value


def degrees_to_counts(degrees: float) -> int:
    scaled = degrees * COUNTS_PER_DEGREE
    return math.floor(scaled + .5) if scaled >= 0 else math.ceil(scaled - .5)


def position_frame(tilt_counts: int, pan_counts: int) -> CanFrame:
    # C decodes each signed int32 in byte order [2,3,0,1].
    data = bytearray()
    for counts in (tilt_counts, pan_counts):
        value = counts.to_bytes(4, "big", signed=True)
        data.extend(value[2:] + value[:2])
    return CanFrame(POSITION_ID, bytes(data))
