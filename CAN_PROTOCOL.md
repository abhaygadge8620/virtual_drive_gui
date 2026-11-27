# C-to-Python CAN connection

This is the **software transport contract** for the Python drive simulator. Your C-side CAN transport must implement it. It is not an existing hardware CAN-over-Ethernet protocol. The supplied C source and executable are not changed by this project.

The CAN IDs, axis encoding, command payloads and position byte order below come from `drive_can.c` in the supplied source ZIP. Motor off/on and abrupt stop also appear in the bundled CAN protocol document. The UDP wrapper and endpoint ports are new simulator settings.

## Endpoints

| Endpoint | Default |
|---|---|
| Python CAN listener | `169.254.214.170:53021` |
| C CAN socket (bind before sending) | `169.254.214.171:53020` |
| Python Modbus listener | `169.254.214.170:53011` |
| C Modbus socket | `169.254.214.171:53010` |

These defaults come from `config.wsl.ini` and `config.virtual-adapter.ini`. Both use the `dummy0` addresses `169.254.214.170` (simulator) and `169.254.214.171` (C app). Loopback still works: `config.loopback.ini` keeps CAN on `127.0.0.1:53021` (simulator) and `127.0.0.1:53020` (C app). You can also enter `127.0.0.1` directly in the GUI.

Both programs run in the same WSL instance. Configure these under **Connection > CAN over UDP** or `[CAN]` in the Python INI. The CAN and Modbus sockets are separate. The simulator accepts CAN datagrams only from the configured CAN peer IP **and port**. It replies to that socket from the configured CAN listener address. Alternate local virtual-interface addresses can be configured on both sides.

## Datagram layout: exactly 16 bytes

One datagram contains one classic CAN frame. The layout matches the usual 16-byte Linux `can_frame` representation on **little-endian** hosts, with reserved fields zero. UDP serialization always uses the explicit little-endian layout below, regardless of host byte order. Do not send JSON, a Modbus CRC, the vendor's `VCI_CAN_OBJ` memory layout, or multiple frames in one datagram.

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | Little-endian unsigned CAN ID with flags |
| 4 | 1 | DLC, 0..8; drive requests use 8 |
| 5 | 3 | Zero reserved bytes |
| 8 | 8 | Data; zero unused bytes. RTR frames contain eight zero bytes here |

CAN ID bits 0..10 contain the standard identifier. Bit `0x40000000` marks an RTR request. Extended IDs, CAN error frames and CAN FD are rejected. Data words **inside the payload** use the big-endian ordering described below.

### Position request and response

Send standard ID `0x201`, RTR=1, DLC=8:

```text
01 02 00 40 08 00 00 00 00 00 00 00 00 00 00 00
```

The reply uses ID `0x201`, RTR=0, DLC=8:

```text
01 02 00 00 08 00 00 00 TT TT TT TT PP PP PP PP
```

The first four payload bytes describe TILT, and the last four describe PAN. Each value is a signed 32-bit encoder count, with the low 16-bit word first and the high 16-bit word second. Bytes within each word are big-endian. This matches the C decoders' byte order `[2,3,0,1]` and `[6,7,4,5]`.

```text
counts = round_half_away_from_zero(drive_degrees * 4096 / 2.25)
drive_degrees = signed_counts * 2.25 / 4096
```

For TILT=-2.25 degrees and PAN=+2.25 degrees, the complete reply is:

```text
01 02 00 00 08 00 00 00 F0 00 FF FF 10 00 00 00
```

Feedback uses **drive coordinates**. Apply logical-axis inversion in the C application as it already does. Do not invert a second time in the simulator. Counts are derived from the same sampled axis state as the Modbus feedback and the GUI's CAN feedback field. Default sampling is 50 Hz; the GUI refreshes at 10 Hz. Actual simulated position is also shown continuously on Drive Control, Drive Status and Virtual Motion.

There is no unsolicited CAN broadcast by default. Poll using RTR requests as the C source does. The Python CAN indicator becomes **UP only after a recognized position poll gets a valid reply sent**. It changes to Stale after the configured freshness timeout, and to Stopped when stopped. This indicator cannot prove that the remote C process consumed the reply.

## Commands: ID 0x001, RTR=0, DLC=8

All command datagrams begin with `01 00 00 00 08 00 00 00`, followed by the eight-byte payload. Payload byte 2 is the axis: **0=TILT, 1=PAN**. Payload byte 3 is the command number. Send a separate frame for each axis; selector 3 is only a Modbus convention.

### Command 41 (0x29): angular speed and acceleration

| Payload bytes | Meaning |
|---|---|
| 0..1 | Zero |
| 2 | Axis |
| 3 | 41 |
| 4..5 | Big-endian uint16, shared acceleration/deceleration in degrees/s² × 100 |
| 6..7 | Big-endian uint16, velocity in degrees/s × 1000 |

Both values must be nonzero. The C sender uses the lower requested acceleration/deceleration when they differ. The simulator applies this profile to angular motion; Modbus's linear mm/s profile stays independent.

PAN velocity 2 degrees/s, acceleration/deceleration 4 degrees/s²:

```text
01 00 00 00 08 00 00 00 00 00 01 29 01 90 07 D0
```

### Command 40 (0x28): move to degree target

Encode a signed int32 target in centidegrees. Payload bytes 0..1 hold its high word; bytes 6..7 hold its low word. Bytes 4..5 must be zero.

PAN target +10 degrees:

```text
01 00 00 00 08 00 00 00 00 00 01 28 00 00 03 E8
```

TILT target -20 degrees:

```text
01 00 00 00 08 00 00 00 FF FF 00 28 00 00 F8 30
```

Send command 41 before command 40. A valid profile remains available until reset. Repeated move commands retarget the existing trajectory while preserving velocity. Current position advances with acceleration/deceleration; it does not jump to the target.

The axis must be enabled, its simulated brake released, and no fault latched. Use the C application's existing Modbus enable/brake commands, or **Drive Control > Power on (release brakes + enable)**. Command 40 does not automatically enable an axis. Targets outside the configured angular limits are rejected without changing the target. Default drive-coordinate limits are TILT -50..0 and PAN -90..90 degrees.

### Other supported commands

All remaining payload data bytes must be zero: `[0,0,axis,command,0,0,0,0]`.

| Decimal code | Behavior |
|---|---|
| 12 | Reset CAN motion parameters: stop, hold current position, clear the CAN profile; preserve encoder coordinates, faults, enable and brake state |
| 21 | Disable axis and stop |
| 22 | Enable axis; brake state stays unchanged |
| 23 | Reset drive: clear faults, stop, require a new CAN profile |
| 24 | Smooth halt with the current deceleration |
| 25 | Immediate stop without adding an emergency fault |
| 39 | Immediate stop and latch emergency fault |

Reset behavior is an explicit simulator policy; physical firmware reset persistence is not established by the supplied source. In particular, command 12 does not re-zero encoder position. CAN and Modbus share enable/brake/fault state, limits, position and degree targets. Unsupported command codes are rejected.

CAN commands have **no response echo or invented acknowledgment frame**, matching the supplied C driver's expectations. Check position polls, the GUI's last command/rejection, and Packet Monitor. The simulator does not implement every command from the broader hardware protocol.

## C-side transport responsibilities

1. Open and bind one software CAN UDP socket to the configured C peer endpoint.
2. Translate each outgoing CAN frame into the 16-byte layout and send it to the Python CAN endpoint. Keep the existing command payloads unchanged.
3. Translate replies into the C application's CAN receive representation: ID=0x201, RemoteFlag=0, ExternFlag=0, DataLen=8, Data=the eight received payload bytes.
4. Preserve receive timeouts, poll/retry behavior and error reporting. A successful UDP send means only that a datagram was submitted; it does not confirm command acceptance.
5. Keep Modbus traffic on its existing socket. Do not mix the two protocols or mark CAN healthy solely because Modbus is working.

The Python package contains no replacement C executable, native library or C test harness. You implement the C-side software transport separately. If your changed C program already uses another framing scheme or SocketCAN, it must be adapted to this contract or the Python transport must be adjusted to match; that integration is not automatic.

## Fault controls

Communication timeout and packet loss suppress CAN requests before applying commands. Latency delays position replies, while commands apply on receipt. Invalid-length injection truncates replies and does not establish CAN UP. Encoder freeze/noise affects sampled CAN feedback. CRC corruption applies only to Modbus because this software CAN wrapper has no CRC field. Pending replies and packet history are bounded.
