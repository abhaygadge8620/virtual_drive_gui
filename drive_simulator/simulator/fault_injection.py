from dataclasses import dataclass


@dataclass
class FaultInjection:
    enabled: bool = True
    packet_loss_percent: float = 0
    latency_ms: float = 0
    communication_timeout: bool = False
    corrupt_crc: bool = False
    invalid_length: bool = False
    encoder_freeze: bool = False
    noise_enabled: bool = False
    noise_std_deg: float = .01

    @classmethod
    def from_settings(cls, cfg):
        return cls(**{name: (cfg.flag("FAULT_INJECTION", name) if isinstance(field.default, bool)
                            else cfg.number("FAULT_INJECTION", name))
                      for name, field in cls.__dataclass_fields__.items()})

    def corrupt(self, frame: bytes) -> bytes:
        if not self.enabled:
            return frame
        if self.corrupt_crc:
            frame = frame[:-1] + bytes((frame[-1] ^ 1,))
        if self.invalid_length:
            frame = frame[:-1]
        return frame
