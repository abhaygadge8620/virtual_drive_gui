# Simulator architecture

## Data flow

```mermaid
flowchart LR
    C[Local software peer] -->|RTU UDP| N[UDP worker]
    N --> V[Source / length / CRC validation]
    V --> P[Protocol parser]
    P --> D[Locked virtual drive / registers]
    D --> E[Response encoder]
    E --> Q[Bounded reply delay heap]
    Q -->|Reply to sender| C
    S[Fixed-step simulation worker] --> D
    D --> T[Telemetry snapshot]
    T --> G[Qt main thread / timer]
    N --> L[Bounded packet history / log queue]
    L --> G
    L --> F[Rotating local logs]
```

There is no actuator-forwarding path. The application does not instantiate original C drivers, CAN devices, multicast clients or WCS connections.

## Modules

| Module | Responsibility |
|---|---|
| `config.py`, `config_schema.json`, INI files | Typed configuration, unknown-key rejection, finite/range/unit validation, atomic save |
| `protocol/` | Immutable packet dataclasses, CRC, exact framing/echo validation, source-defined register/command/alarm tables |
| `simulator/virtual_drive.py` | TILT/PAN instances, locked registers, atomic writes, command validation, telemetry sampling |
| `simulator/motion_model.py` | Degree or mm trajectory, velocity/acceleration/deceleration, target/velocity/halt modes |
| `simulator/simulation_clock.py` | Fixed steps, speed multiplier, pause, bounded catch-up |
| `simulator/fault_injection.py` | Synthetic fault settings and response corruption |
| `network/adapter_manager.py` | psutil + Windows native adapter metadata, explicit address/interface validation |
| `network/udp_server.py` | Single socket owner, peer checks, scheduled replies, statistics |
| `network/packet_logger.py` | Immutable records, bounded history, CSV export |
| `runtime.py` | Worker lifecycle, logging queue/rotation, diagnostics |
| `gui/` | Seven Qt tabs, GUI-thread widget updates |
| `tests/client.py` | Python UDP helper used only by automated tests; excluded from delivery |

## Threads and lifecycle

The Qt main thread handles widgets and a default 10 Hz display timer. Adapter scanning uses a short-lived QThread. A dedicated Python thread owns the UDP socket and never updates widgets. Another advances simulation at 100 Hz and samples telemetry at 50 Hz. A logging listener writes rotated files from a bounded queue.

The virtual model uses one reentrant lock. Consumers receive copied snapshots and immutable packet records. A separate statistics lock protects counters; paths avoid acquiring the model lock while holding the statistics lock. The model lock is not held while awaiting network input. Socket receive timeout is capped at 100 ms. Reply delays use a heap, not sleeps in the receive loop.

GUI start creates a fresh model. Stop signals workers, joins them, closes the owned socket, disables axes and marks the state disconnected. Pending replies are discarded and counted. Restart, failed bind and port release are tested. Workers are non-daemon threads. Errors surface in Diagnostics and halt the runtime. Window close stops timers/workers; logs are drained after workers finish.

## Clock and motion

Wall intervals use `time.monotonic`; packet timestamps are UTC. Manual `drive.step(dt)` supports deterministic tests without real sleeps. Speed changes the number of fixed steps. Pause freezes model time while commands/status remain responsive. A scheduler stall contributes at most 100 ms per iteration to catch-up; discarded wall time is reported.

The trajectory integrates constant-acceleration segments analytically within each fixed step, splitting at acceleration/cruise/braking transitions. This preserves acceleration/deceleration at target arrival. Retargeting preserves velocity. A target moved inside the stopping distance may require reversal. Hard boundaries and immediate fault/disable/estop stops take priority over smooth ramps.

Degree/mm coordinates are independent: source kinematic coupling is UNKNOWN. Angular profiles are explicitly synthetic INI parameters. Linear profiles use wire registers and configured caps. RPM, current, voltage, counts, probe and firmware metadata are fixtures. Non-physical assumptions are documented in the protocol mapping and visible through units/validity labels.

## Bounds and diagnostics

Defaults: 512 pending replies, 2,000 packet records, 1,200 plot samples, 200 transitions, 4,096 log records, 5 MB per log and three backups. Oversized packets retain actual byte length but store at most 256 bytes of hex. Queue overflow increments drop counters. Disk logging cannot grow memory without bound or block network handling. Expensive tables/plots redraw while visible; plot history collects on every GUI refresh.

Processing latency measures accepted request validation/model/encoding time, excluding injected delay. RX/TX timestamps, source rejection, invalid/rejected/dropped counters, pending replies, errors, worker health and log drops are separate. Peer freshness is diagnostic; no undocumented motor watchdog is added.

## Test boundaries

Protocol/model tests, localhost sockets, offscreen Qt rendering and the local KM-TEST adapter are covered. Reference vectors come from original C serializers in a capture-only executable with no sockets. The original Windows C Modbus transport is stubbed and is not claimed to work. Hardware conformance, physical dynamics, external LCU/CAN integration and network infrastructure outside the host are not claimed as tested.
