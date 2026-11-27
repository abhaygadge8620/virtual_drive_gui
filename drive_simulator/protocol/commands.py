from enum import IntEnum, IntFlag


class Function(IntEnum):
    READ_HOLDING = 3
    READ_INPUT = 4
    WRITE_SINGLE = 6
    WRITE_MULTIPLE = 16


class Fault(IntFlag):
    SHORT_CIRCUIT = 0x0001
    HEALTHY = 0x0002
    RATED_CURRENT = 0x0004
    OVER_TEMPERATURE = 0x0008
    OVER_VOLTAGE = 0x0010
    UNDER_VOLTAGE = 0x0020
    MOTION_ERROR = 0x0040
    DISABLED = 0x0080
    EEPROM = 0x0100
    COMMUTATION = 0x0200
    LOCK_ROTOR = 0x0400
    EMERGENCY = 0x0800
    COMMAND_ERROR = 0x4000
    MOTION_COMPLETE = 0x8000


ALARMS = tuple(f for f in Fault if f not in (Fault.HEALTHY, Fault.DISABLED, Fault.MOTION_COMPLETE))
COMMAND_REGISTERS = {439: "OUTPUTS", 445: "HALT", 446: "ESTOP", 447: "DISABLE",
                     448: "ENABLE", 449: "RESET", 451: "MOVE_MM", 452: "HOME",
                     453: "FORWARD", 454: "REVERSE"}
# Two-word slots. The source consumes the first word of feedback pairs.
HOLDING_FIELDS = {282: ("POSITION", "mm", 100), 284: ("VELOCITY", "mm/s", 1),
                  286: ("ACCEL", "mm/s²", 1), 288: ("DECEL", "mm/s²", 1),
                  310: ("HOME_OFFSET", "deg", 100), 314: ("DEG_POS", "deg", 100),
                  316: ("DEG_LOW", "deg", 100), 318: ("DEG_UPP", "deg", 100)}
INPUT_FIELDS = {350: ("VERSION", "raw"), 352: ("REVISION", "raw"), 354: ("RELEASE_DATE", "raw"),
                408: ("ABS_COUNT", "raw"), 410: ("ABS_POS_DEG", "deg"),
                412: ("ABS_POSITION", "mm"), 414: ("POS_DEG", "deg"),
                416: ("POS_MM", "mm"), 418: ("RPM", "rpm"), 420: ("CURRENT", "A"),
                424: ("STATUS", "bits")}


def command_name(function: int, address: int, degree_register=458) -> str:
    if function == Function.WRITE_SINGLE:
        return (COMMAND_REGISTERS | {degree_register: "MOVE_DEG"}).get(address, f"UNSUPPORTED@{address}")
    try:
        return f"{Function(function).name}@{address}"
    except ValueError:
        return f"UNSUPPORTED_FC{function:02X}"
