import struct
from .parser import Request, parse_request
from .validation import append_crc


def encode_request(request: Request) -> bytes:
    r = request
    if r.function in (3, 4):
        body = struct.pack(">BBHH", r.unit, r.function, r.address, r.count)
    elif r.function == 6:
        if len(r.values) != 1:
            raise ValueError("FC06 requires one value")
        body = struct.pack(">BBHH", r.unit, r.function, r.address, r.values[0])
    elif r.function == 16:
        if r.count != len(r.values):
            raise ValueError("FC10 value count mismatch")
        body = struct.pack(">BBHHB", r.unit, r.function, r.address, r.count, r.count * 2)
        body += struct.pack(f">{r.count}H", *r.values)
    else:
        raise ValueError(f"Unsupported function {r.function}")
    frame = append_crc(body)
    parse_request(frame)
    return frame


def read_response(request: Request, values: tuple[int, ...] | list[int]) -> bytes:
    if len(values) != request.count:
        raise ValueError("Response register count mismatch")
    return append_crc(struct.pack(">BBB", request.unit, request.function, len(values) * 2)
                      + struct.pack(f">{len(values)}H", *values))


def write_response(request: Request) -> bytes:
    value = request.values[0] if request.function == 6 else request.count
    return append_crc(struct.pack(">BBHH", request.unit, request.function, request.address, value))


def exception_response(request: Request, code: int) -> bytes:
    return append_crc(bytes((request.unit, request.function | 0x80, code)))
