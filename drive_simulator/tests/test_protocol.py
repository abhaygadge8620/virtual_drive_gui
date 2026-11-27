import json
from pathlib import Path
import random
import pytest

from drive_simulator.protocol.parser import Request, parse_request
from drive_simulator.protocol.encoder import encode_request, read_response, write_response, exception_response
from drive_simulator.protocol.decoder import decode_response
from drive_simulator.protocol.validation import ProtocolError, append_crc, crc16_modbus


@pytest.mark.parametrize("hex_frame,function,address,value", [
    ("0104003c0002b1c7", 4, 60, 2),
    ("010300060002240a", 3, 6, 2),
    ("0106006a00016816", 6, 106, 1),
    ("01100000000204000a0000d3ad", 16, 0, 2),
])
def test_pdf_query_vectors(hex_frame, function, address, value):
    frame = bytes.fromhex(hex_frame)
    request = parse_request(frame)
    assert (request.function, request.address) == (function, address)
    assert (request.values[0] if function == 6 else request.count) == value
    assert encode_request(request) == frame


def test_crc_independent_check_string():
    assert crc16_modbus(b"123456789") == 0x4B37


@pytest.mark.parametrize("frame", [
    b"", b"\x01\x03", b"\0" * 257,
    bytes.fromhex("0104003c0002b1c6"),
    append_crc(bytes.fromhex("01030006000200")),
    append_crc(bytes.fromhex("010300060000")),
    append_crc(bytes.fromhex("01030006007e")),
    append_crc(bytes.fromhex("0103ffff0002")),
    append_crc(bytes.fromhex("0110011a000204000100")),
    append_crc(bytes.fromhex("0110011a0002020001")),
    append_crc(bytes.fromhex("0110011a000004")),
    append_crc(bytes.fromhex("000300060002")),
    append_crc(bytes.fromhex("f80300060002")),
])
def test_malformed_packets(frame):
    with pytest.raises(ProtocolError):
        parse_request(frame)


@pytest.mark.parametrize("function", [3, 4, 6, 16])
def test_response_codec(function):
    request = Request(1, function, 314, 2 if function != 6 else 1, (0xFC18, 0xFFFF) if function == 16 else (3,) if function == 6 else ())
    frame = read_response(request, [100, 0]) if function in (3, 4) else write_response(request)
    decoded = decode_response(frame, request)
    assert decoded.unit == 1
    assert decoded.exception is None
    if function in (3, 4):
        assert decoded.values == (100, 0)
    else:
        assert decoded.address == 314


def test_bad_write_echo_and_response_counts():
    request = Request(1, 6, 448, 1, (3,))
    with pytest.raises(ProtocolError):
        decode_response(write_response(Request(1, 6, 447, 1, (3,))), request)
    with pytest.raises(ProtocolError):
        decode_response(read_response(Request(1, 4, 414, 1), [0]), Request(1, 4, 414, 2))
    with pytest.raises(ProtocolError):
        decode_response(write_response(Request(2, 6, 448, 1, (3,))), request)


def test_unsupported_function_exception():
    request = parse_request(append_crc(bytes.fromhex("0141")))
    response = decode_response(exception_response(request, 1), request)
    assert response.exception == 1
    assert response.function == 0xC1


def test_bounded_parser_fuzz():
    randomizer = random.Random(42)
    for _ in range(1500):
        data = randomizer.randbytes(randomizer.randrange(0, 400))
        if len(data) > 2 and randomizer.choice([True, False]):
            data = append_crc(data)
        try:
            request = parse_request(data)
            assert isinstance(request, Request)
        except ProtocolError:
            pass


def test_original_c_encoder_vectors():
    fixture = Path(__file__).parent / "fixtures" / "original_c_vectors.json"
    vectors = json.loads(fixture.read_text(encoding="utf-8"))
    assert len(vectors["vectors"]) >= 20
    for vector in vectors["vectors"]:
        values = tuple(vector["request"].pop("values"))
        request = Request(**vector["request"], values=values)
        assert encode_request(request).hex() == vector["hex"], vector["name"]
