"""Python-only UDP helper for the simulator's automated tests."""
import socket

from ..network.adapter_manager import validate_bind
from ..protocol.parser import Request
from ..protocol.encoder import encode_request
from ..protocol.decoder import decode_response


class MockClient:
    def __init__(self, destination=("127.0.0.1", 53011), bind=("127.0.0.1", 53010), unit=1, timeout=.5):
        validate_bind(destination[0])
        validate_bind(bind[0])
        self.unit = unit
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.socket.bind(bind)
            self.socket.connect(destination)
            self.socket.settimeout(timeout)
        except OSError:
            self.socket.close()
            raise

    def exchange(self, request):
        self.socket.send(encode_request(request))
        response = decode_response(self.socket.recv(65535), request)
        if response.exception is not None:
            raise RuntimeError(f"Simulator exception {response.exception}")
        return response

    def command(self, register, axis):
        return self.exchange(Request(self.unit, 6, register, 1, (axis,)))

    def write(self, register, values):
        return self.exchange(Request(self.unit, 16, register, len(values), tuple(values)))

    def read(self, register, count=2, function=4):
        return self.exchange(Request(self.unit, function, register, count)).values

    def close(self):
        self.socket.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
