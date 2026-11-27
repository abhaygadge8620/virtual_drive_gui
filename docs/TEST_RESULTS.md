# CAN/UDP simulator verification

Verified on 2026-11-25 in WSL/Ubuntu.

- Full Python suite: **145 passed, 1 skipped** in 11.27 seconds. The skipped Windows virtual-adapter test is opt-in. Evidence: `pytest-results.xml`.
- CAN tests cover the 16-byte wire layout, signed targets, axis encoding, profile scaling, position-count byte order, shared CAN/Modbus state, motion/interlocks, reset/halt/emergency stop, malformed frames, wrong peers, freshness, fault injection, failed-bind rollback and worker shutdown/restart.
- GUI integration tests send CAN datagrams and verify that displayed position, CAN feedback, command text and plot history change during motion.
- `dummy0` has both `169.254.214.170/16` and `169.254.214.171/16`.
- The default Linux headless command ran for 20 seconds and exited successfully. Its log contains exactly:
  `CAN/UDP listening on ('169.254.214.170', 53021); peer ('169.254.214.171', 53020)`.
  Evidence: `dummy0-simulator-startup.log`.
- At the user's request, the existing sibling C application was built with `make realsim -j4`. This selects its existing UDP ControlCAN backend and produces `bin/realsim/drive_control`; no C source edits were made.
- That executable ran with `--config config.realsim.ini --no-tui --run-seconds 12` alongside the simulator. It reported **drive=UP, can=UP**, sent the startup CAN reset/profile commands, and both processes exited with code 0. Evidence: `realsim-c-startup.log`. This is a startup/connection check, not an end-to-end test of all C commands.
- A separate Python-only live GUI check used CAN/UDP over the same dummy0 addresses. CAN showed UP while TILT and PAN moved toward their requested targets; at capture their model positions were -14.64 and +4.64 degrees. Evidence: `screenshots/can-live-motion.png` and `screenshots/can-connection.png`.
- The endpoint migration did not change the frame format, IDs, byte order or command handling. The loopback profile retains 127.0.0.1 for both CAN endpoints.
- The rebuilt simulator delivery contains Python runtime code, configuration, launch/setup helpers and protocol documentation. C executables, libraries, sources, tests, development tools, logs and environments are excluded.

## Scope

The simulator implements the CAN command subset and software transport in CAN_PROTOCOL.md. Real USB-CAN hardware, electrical behavior and every command in the full hardware protocol are not simulated. External I/O, IMU, WCS and MQTT services remain separate. CAN command 12 reset semantics and the synthetic drive model are documented simulator policies.
