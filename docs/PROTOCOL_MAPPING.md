# Protocol compatibility mapping

This simulator replaces the drive UDP responder only. Wire formats are evidenced by the original C frame builders, existing Python emulator and bundled Modbus PDFs. See `EXISTING_DRIVE_ANALYSIS.md` for source roles and uncertain behavior.

## Packet formats

Notation: U=unit byte; F=function byte; A=BE uint16 address; N=BE uint16 count; V=BE uint16 word; B=byte count; CRC=Modbus CRC16, low byte first. The original client generally splits reads above 4 registers and writes above 8, although RTU frame limits permit 125/123 respectively. The simulator accepts complete datagrams within RTU limits.

| Message | ID | Direction at simulator | Packet size | Fields | Implemented / tested |
|---|---|---|---|---|---|
| Read holding | 03 | RX | 8 | U F A N CRC | Yes / PDF + C vectors + socket/model tests |
| Read input | 04 | RX | 8 | U F A N CRC | Yes / PDF + C vectors + telemetry tests |
| Read reply | 03/04 | TX | 5+2N | U F B V… CRC | Yes / serialization and socket tests |
| Write single command | 06 | RX/TX | 8 | U F A V CRC; echo on success | Yes / PDF + C vectors + transitions |
| Write parameters | 10 | RX | 9+2N | U F A N B V… CRC | Yes / C vectors + atomic multi-field tests |
| Write multiple acknowledgement | 10 | TX | 8 | U F A N CRC | Yes / echo validation |
| Exception | F OR 80 | TX | 5 | U exception-F code CRC | Yes / unsupported command/function tests |

CRC init is FFFF and reflected polynomial A001. There is no MBAP header, sequence counter, JSON payload, padding or unsolicited drive publish packet. Both PDF sample queries and 39 original-C-generated queries are checked byte-for-byte. The CRC known-answer string `123456789 -> 4B37` is also tested.

## Command compatibility

All commands use unit 1 by default (configurable 1..247). Axis selectors are 1=TILT, 2=PAN, 3=BOTH. A successful acknowledgement means the virtual command passed simulator validation. Real firmware rejection behavior is not completely documented.

| Command | Register / ID | RX/TX | Packet size | Implemented | Tested |
|---|---|---|---|---|---|
| Output / virtual brake mask | 439 | FC06 / echo | 8 / 8 | 0000, 0800, 1000, 1800 | Yes |
| Halt | 445 | FC06 / echo | 8 / 8 | Decelerate using active profile | Yes |
| Emergency stop | 446 | FC06 / echo | 8 / 8 | Immediate stop, latch emergency bit | Yes |
| Disable | 447 | FC06 / echo | 8 / 8 | Disable, stop | Yes |
| Enable | 448 | FC06 / echo | 8 / 8 | Enable; preserve alarm latch | Yes |
| Reset | 449 | FC06 / echo | 8 / 8 | Clear virtual alarms; stop | Yes |
| Linear position move | 451 | FC06 / echo | 8 / 8 | Independent mm trajectory | Yes |
| Home degree move | 452 | FC06 / echo | 8 / 8 | Virtual zero; physical homing UNKNOWN | Yes |
| Velocity forward | 453 | FC06 / echo | 8 / 8 | Positive mm/s trajectory | Yes |
| Velocity reverse | 454 | FC06 / echo | 8 / 8 | Negative mm/s trajectory | Yes |
| Degree move | 455 | FC06 / echo | 8 / 8 | Configured profile=455 only | Yes |
| Degree move with limit checking | 458 | FC06 / echo | 8 / 8 | Default runtime profile | Yes |
| Unknown command | Other | FC06 / exception 02 | 8 / 5 | Explicit rejection/log | Yes |
| Unknown function | Other | RX / exception 01 | Varies / 5 | Explicit rejection/log | Yes |

The C output helper emits high-byte masks 10/18. The simulator maps bit 4 to virtual TILT brake release and bit 3 to PAN, consistent with the old Python emulator. Physical brake timing is UNKNOWN. Returned IO high byte reflects the simulated output mask.

## Parameter and telemetry coverage

Axis-local bases below are TILT. PAN adds 500. Shared registers do not add an offset. Every listed scalar occupies a pair. Writes require complete pairs; sparse/unknown addresses and partial-pair writes are rejected atomically.

| Base | Field | FC | Low word | Upper word | Coverage |
|---|---|---|---|---|---|
| 148 shared | Connection probe | 03 | Configured fixture, default 1 | 0 | Socket tested |
| 282 | Linear target | 03/10 | signed centi-mm | sign extension | Batched profile + motion |
| 284 | Linear velocity | 03/10 | positive integer mm/s | 0 | Batched write and limits |
| 286 / 288 | Accel / decel | 03/10 | positive integer mm/s² | 0 | Independent ramp limits |
| 310 | Home offset | 03/10 | signed centidegrees | 0 per C writer | Store/readback; physical effect UNKNOWN |
| 314 | Degree target | 03/10 | signed centidegrees | sign extension | Target/write/motion |
| 316 / 318 | Degree lower / upper limit | 03/10 | signed centidegrees | sign extension | Startup writes, bound validation |
| 350 / 352 / 354 | Version / revision / date | 04 | Configured raw fixtures | 0 | Six-word block |
| 408 | Absolute encoder count | 04 | Configured raw fixture | 0 | Encoded; derivation UNKNOWN |
| 410 / 414 | Absolute / resolver degrees | 04 | unsigned cdeg, 0..35999 | 0 | Negative-angle wrap and socket feedback |
| 412 / 416 | Absolute / relative mm | 04 | signed centi-mm | sign extension | Unit separation |
| 418 | RPM | 04 | Configured raw fixture | 0 | Encoded; coupling UNKNOWN |
| 420 | Current | 04 | signed current ×100 | sign extension | Encoded fixture |
| 422 shared | IO | 04 | low DI byte / high DO byte | 0 | Limit/input/output packing |
| 424 | System/fault status | 04 | documented bit field | 0 | Every alarm parameterized |
| 426 shared | DC bus voltage | 04 | integer volts | 0 | Encoded fixture |

`main.c:sync_drive_axis_limits` proves logical limits are inverted before transmission. Default TILT drive-coordinate limits are -50..0, PAN -90..90. The simulator does not invert a second time. Register limits must stay inside configured SIL bounds and cannot exclude the current virtual position.

## Validation and faults

- Wrong source IP/port or unit: no reply; counted/logged.
- Bad CRC, invalid length, inconsistent byte count, invalid count or address wrap: no reply; no state mutation.
- Unsupported CRC-valid address/function: evidenced exception format, code 02/01.
- Invalid parameter/selector: exception 03; blocked virtual motion: exception 04. These are simulator policies; hardware behavior is UNKNOWN.
- Source alarm bits are exposed; health/disabled/complete are derived flags.
- CRC corruption, invalid length, timeout, loss, noise and encoder freeze are synthetic. No encoder alarm bit is invented.
- RX loss/timeout drops before processing. Latency and response delay defer reply transmission after command acceptance. Queue overflow drops new requests before mutation.

## Exclusions

CAN is native CAN/ControlCAN, with no evidenced Ethernet bridge. TCP belongs to WCS/LCU; multicast belongs to LCU/I/O/IMU. These endpoints are documented but not implemented here. Angular trajectories are synthetic because mm-to-deg conversion is UNKNOWN. Physical electrical behavior, absolute offsets, servo lag, firmware reset timing and watchdog behavior are not hardware-validated. No original executable or hardware SDK is launched.
