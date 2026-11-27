import struct
from dataclasses import dataclass
from .parser import Request
from .validation import ProtocolError, validate_frame


@dataclass(frozen=True)
class Response:
    unit: int
    function: int
    values: tuple[int, ...] = ()
    address: int | None = None
    value_or_count: int | None = None
    exception: int | None = None


def decode_response(frame: bytes, request: Request | None = None) -> Response:
    validate_frame(frame)
    unit, function = frame[:2]
    if request and (unit != request.unit or function & 0x7F != request.function):
        raise ProtocolError("Response unit/function does not match request")
    if function & 0x80:
        if len(frame) != 5:
            raise ProtocolError("Exception length must be 5")
        return Response(unit, function, exception=frame[2])
    if function in (3, 4):
        count = frame[2]
        if count == 0 or count % 2 or len(frame) != count + 5:
            raise ProtocolError("Invalid response byte count")
        if request and count != request.count * 2:
            raise ProtocolError("Response count does not match request")
        return Response(unit, function, struct.unpack(f">{count // 2}H", frame[3:-2]))
    if function in (6, 16):
        if len(frame) != 8:
            raise ProtocolError("Write response must be 8 bytes")
        address, value = struct.unpack(">HH", frame[2:6])
        if request:
            expected = request.values[0] if function == 6 else request.count
            if (address, value) != (request.address, expected):
                raise ProtocolError("Write echo does not match request")
        return Response(unit, function, address=address, value_or_count=value)
    raise ProtocolError("Unsupported response function")
