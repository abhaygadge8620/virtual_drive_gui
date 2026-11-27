# Existing drive analysis

Analysis date: 2026-11-23. This report was written before implementing the new protocol layer.

## Evidence and preservation

The supplied `DRIVE_LCU_WCS_MQTT.zip` contains 224 files (5,887,127,604 uncompressed bytes). All 140 source, configuration, build, documentation and PDF files were extracted without modification under `existing_source/DRIVE_LCU_WCS_MQTT/`. Compiled binaries, object files and multi-gigabyte logs were initially left in the archive rather than extracted. See the final archive observation below. `SOURCE_ARCHIVE_MANIFEST.json` records every entry, CRC and extracted-file SHA-256. `SOURCE_REVIEW_INDEX.json` inventories every extracted non-PDF file, functions and transport calls. All three PDFs were text-extracted for comparison. Log prefixes were sampled; they are not a verified packet capture corpus.

The core protocol, parameter, feedback, command, executor, configuration and existing Python simulator paths were traced directly. Other application modules and vendored libraries were indexed for their roles and dependencies; this is not a line-by-line correctness audit of every vendor implementation.

## Architecture discovered

```text
WCS software -- TCP / length-prefixed JSON --> LCU middleware
                                               |
                  +----------------------------+---------------------+
                  |                            |                     |
           Modbus RTU / UDP              USB-CAN / SocketCAN    UDP multicast
                  |                            |                 status / IO / IMU
              drive device                 drive device
                  ^
        new simulator replaces this endpoint only
```

The LCU runs command ingestion, command arbitration/execution, Modbus serialization, feedback polling, telemetry publication and I/O workers. Discrete commands use a FIFO, while overwriteable per-axis motion intent is coalesced. The new application replaces the drive's UDP endpoint, not the LCU, external I/O provider, CAN adapter or IMU. There is no evidence of a CAN-over-Ethernet encapsulation to implement. MQTT source is present but is not in the current Makefile's runtime source list.

| Interface | Role and source endpoint | Simulator scope |
|---|---|---|
| Drive Modbus RTU-over-UDP | LCU client `169.254.214.171:53010`; drive responder `169.254.214.170:53011`; unit 1 | Implement responder; default bind/peer loopback |
| WCS TCP | LCU server `169.254.214.171:6001`; WCS configuration `.172:6000` | Document only; not a drive server interface |
| LCU telemetry | UDP multicast `239.255.0.1:50100`, interface `.171`, TTL 1 | LCU owns publication; no synthetic replacement |
| Digital I/O | JSON multicast `239.255.0.2:50009` | External subsystem, excluded |
| IMU | UMC1 multicast `239.255.0.2:50000` | External subsystem, excluded |
| CAN | `drive_can.c` uses ControlCAN SDK; generic telemetry also has SocketCAN | Discovered but unsupported by Ethernet-only simulator; no hardware SDK loaded |

Source addresses above are evidence, not simulator network defaults. The simulator starts stopped, binds an explicitly selected local address, accepts an exact configured peer and only sends replies to that sender. No original application or hardware library is executed.

## Source-to-protocol mapping

Paths below are relative to `existing_source/DRIVE_LCU_WCS_MQTT/`.

| Source / function | Evidence | Meaning |
|---|---|---|
| `modbus_functions.c:create_modbus_socket`, `response_source_matches` | UDP socket, configured local bind and remote IP/port | Requests originate at LCU; replies must originate at drive endpoint |
| `modbus_functions.c:MODBUS_CRC16_Calc`, `read_registers_common` | init FFFF, polynomial A001; CRC low byte first | No MBAP header, transaction ID or invented envelope |
| `modbus_functions.c:read_registers_common` | FC03/04, address/count serialized high byte first | Exactly 8-byte requests; reply `unit,fc,bytecount,words,crc` |
| `modbus_functions.c:write_single_common` | FC06, address/value, 8 bytes | Reply echoes request |
| `modbus_functions.c:write_multi_common` | FC10, address/count/bytecount/words | Request `9+2N` bytes; reply 8 bytes, echoes address/count |
| `drive_parameters.c:WriteSignedScaledPair` | low word is signed 16-bit scaled value; next is sign extension | Negative degree/linear targets use two words; not big-endian 32-bit float |
| `drive_parameters.c:Write_MotionProfile_Block`, `Write_MotionParams_Block` | 8-word / 6-word contiguous writes | All included fields must be applied, not only starting register |
| `drive_command.c:WriteCommandWithRetryOption` | FC06; values 1/2/3 | TILT/PAN/BOTH |
| `drive_command.c:CMD_Solenoid_Set` | register 439; 0x1000 and 0x1800 | Output bits 4 and 3 in high byte; simulated brake policy only |
| `drive_feedback.c:DecodeAngleFeedbackLogicalValue` | unsigned angle centidegrees, wrap at 18000/36000 | Degree feedback wraps to 0..359.99; logical inversion belongs to LCU |
| `drive_feedback.c:Read_Actual_Absolute_Pos_MM`, `Read_Position_MM` | signed low word /100 | Linear feedback is millimetres, not degrees |
| `drive_feedback.c:Read_DriveInfo_Block` | six words starting VERSION; consume 0/2/4 | Paired metadata registers |
| `drive_feedback.c:Decode_FaultStatus_Raw` | named bit masks in `[FAULT_BITS]` | Health, disabled, complete and actual alarms share status word |
| `axis_helper.h:AxisLogicalToDriveValue` | INVERT_DIR on both axes | Incoming wire targets are already inverted; simulator uses drive coordinates |
| `modbus_functions.c:MODBUS_CheckConnection` | holding address 148, count 2 | Probe response supported; value semantics UNKNOWN, old simulator uses 1 |
| `config.ini:[MODBUS]` | 300 ms command/telemetry timeout; retries 1/0 | Client retry behavior; UDP has no connection handshake |
| `config.ini:[TELEMETRY]` | continuous 20 ms; health 5000 ms | Polled drive response; no unsolicited drive telemetry format |
| `lcu_comm.c`, `command_parser.c` | 4-byte BE JSON length; version/id/type/name/body | Upstream middleware interface, excluded from drive emulator |
| `transport.c:transport_publish`, `transport.h` | LCU1 magic 4C435531; 24-byte header | BE u32 magic/u16 version/u16 topic/u32 seq/u64 timestamp/u32 length, then JSON |
| `drive_can.c`, `can_protocol.c`, `can_transport.c` | native CAN frames and vendor API / PF_CAN | No UDP bridge; unsupported here |
| `drive_simulator_gui.py:handle_modbus_request` | existing Tkinter emulator, FC03/04/06/10 | Secondary evidence; contains known deviations below |
| `Scorpio_Modbusframe.pdf`, sections 3, 4.2–4.8 | CRC, packets, units, register table | Corroborates the C path; conflicting runtime config takes precedence explicitly |

## Wire and register facts

All Modbus register addresses and words are unsigned 16-bit big-endian on the wire. CRC16 is little-endian. Unit is one byte. FC03/04 count is 1..125; FC10 count is 1..123; total RTU frame is at most 256 bytes. No serial timing delimiters are added to UDP. The C receiver can coalesce gateway-fragmented replies; the simulator can send a complete valid reply in one datagram. Fragmented requests are not documented.

| Field | TILT / PAN base | Representation |
|---|---|---|
| POSITION | 282 / 782 | signed centi-mm low word plus sign extension |
| VELOCITY / ACCEL / DECEL | 284/286/288; 784/786/788 | integer mm/s, mm/s², mm/s²; C writes zero upper word |
| HOME_OFFSET | 310 / 810 | centidegrees; C writes zero upper word even for negative values |
| DEG_POS | 314 / 814 | signed centidegrees plus sign extension |
| VERSION / REVISION / RELEASE_DATE | 350/352/354; 850/852/854 | raw metadata, actual device values UNKNOWN |
| ABS_ACT_COUNT | 408 / 908 | configured, derivation UNKNOWN; raw fixture only |
| ABS_POS_DEG | 410 / 910 | unsigned centidegrees per C; absent from PDF register table |
| ABS_POSITION / POS_MM | 412/416; 912/916 | signed centi-mm per C |
| POS_DEG | 414 / 914 | unsigned wrapped centidegrees per continuous feedback decoder |
| RPM / ACTUAL_CURRENT | 418/420; 918/920 | raw RPM / current ×100; motor/effector coupling UNKNOWN |
| IO_STATUS | shared 422 | low byte DI, high byte DO; TILT limits 0/1, PAN 3/4 |
| SYSTEM_STATUS / FAULT_STATUS | 424 / 924 | same word; must not shadow faults with a boolean |
| DCBUS | shared 426 | integer volts |

Command registers: solenoid 439; halt 445; estop 446; disable 447; enable 448; reset 449; linear position move 451; home 452; forward 453; reverse 454; degree move **458 in supplied runtime config**, **455 in PDF and C defaults**. The simulator defaults explicitly to 458 to match the supplied config; a selectable config value allows 455. It does not silently treat both as identical commands.

Fault masks: short circuit 0001, healthy 0002, rated current 0004, over-temperature 0008, over-voltage 0010, under-voltage 0020, motion error 0040, disabled 0080, EEPROM 0100, commutation 0200, rotor lock 0400, emergency 0800, command error 4000, complete 8000. No distinct encoder-error bit is evidenced.

## Conflicts and UNKNOWN behavior

1. Runtime command 458 conflicts with documented 455; both profiles will be tested separately.
2. The old Python emulator treats mm as degrees, writes only the first field of batched profiles, emits signed angle feedback and masks faults with SYSTEM_STATUS at the same address. These are not copied.
3. Degree-target commands reuse registers documented as linear speed/acceleration. A verified mm-to-degree kinematic mapping is **UNKNOWN**. The new engine keeps linear and angular positions separate. Linear moves use wire profile values; angular moves use an explicitly synthetic configurable deg/s, deg/s² profile. It never silently relabels wire mm/s as deg/s. RPM/current/count/voltage values may be configurable fixtures, not a physical plant model.
4. PDF output examples have inconsistent decimal/hex notation; C masks 0x1000/0x1800 are the compatibility evidence. Brake behavior is a synthetic interlock inherited from the existing simulator, not verified hardware dynamics.
5. Source logical tilt limits are 0..50 degrees with inversion enabled; corresponding drive-coordinate limits are -50..0. PAN remains -90..90. Initial tilt is chosen inside the interval to avoid starting on a limit. Old Python limits conflict with config.
6. Upper-word meaning of readback scalars is not consistently consumed by C. The simulator uses zero for unsigned quantities, sign extension for signed quantities. Hardware upper-word conformance is **UNKNOWN**.
7. No firmware state enum exists for the device. GUI DISCONNECTED/READY/ENABLED/MOTION/STOPPED/FAULT labels are simulator-derived. Fault flags and command transitions are evidence-based; exact firmware timing, reset persistence, brake dynamics and power-on register values are **UNKNOWN**.
8. Bad-CRC reply policy is not specified by the PDF/C client. New malformed/CRC/wrong-unit requests are dropped and logged; unsupported CRC-valid commands use the exception format evidenced in the old emulator. Strict validation is a simulator policy, not an assertion about hardware behavior.
9. Native CAN command/telemetry behavior is outside this UDP simulator. The supplied runtime enables CAN, so the original C application needs an isolated lab configuration with CAN disabled and Modbus feedback selected. Full unmodified-runtime compatibility is not claimed.

## Implementation boundary

Implement pure Python protocol codecs; independent virtual TILT/PAN state and deterministic fixed-step trajectories; a UDP responder with bounded queues, peer checks, delays/loss/corruption; local adapter discovery; PyQt6 dashboard; mock client restricted to local-machine endpoints; automated localhost and GUI tests. Do not load hardware SDKs or start the original C software. No inferred watchdog stops are introduced: communication freshness is diagnostic, while timeout injection suppresses replies. Tests on a real Windows virtual adapter depend on one being present and identifiable; missing coverage must be reported.

## Additional evidence resolved before implementing limit registers

`Scorpio_Modbusframe-1.pdf` page 10 includes **458: Position Move in Deg Limit Check**, alongside **455: Position Move in deg**. Thus 458 is documented in the alternate PDF, although the older PDF and `ini.c` supported-address warning list omit it. The selected runtime profile uses the documented limit-checking command. Both simulator profiles retain configured SIL boundary enforcement; exact hardware differences between 455 and 458 remain UNKNOWN.

The alternate PDF also documents holding register pairs `316/318` (TILT) and `816/818` (PAN) for signed centidegree lower/upper limits, and input 408/410 for absolute count/degree feedback (PAN 910 has a typographical error in the PDF). `main.c:write_drive_limit_deg` and `sync_drive_axis_limits` write signed low words plus sign extension after transforming logical limits by INVERT_DIR. These holding pairs must be supported for startup compatibility.

`modbus_functions.c` has an important platform limitation: its `_WIN32` transport functions are stubs returning -1; the real Modbus worker and frame builders are in the non-Windows branch. The new Python application supports Windows independently. Testing original C frame builders in a capture-only harness is possible; this is not equivalent to running the original Windows LCU binary.

## Final archive observation

All 140 extracted files still match the initial SHA-256 manifest. The on-disk input ZIP changed during the session from 224 entries / 608,704,202 compressed bytes to 196 entries / 6,711,503 bytes: 28 log entries were removed, and every retained entry has its original size and CRC. No implementation command wrote to that ZIP; the cause is UNKNOWN. The original manifest has been retained, and the implementation preserves the extracted source unchanged. See TEST_RESULTS.md and source-preservation-results.json.
