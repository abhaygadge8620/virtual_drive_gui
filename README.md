# Python Drive Simulator

A Python 3.11+ / PyQt6 drive simulator with Modbus RTU-over-UDP and CAN-over-UDP endpoints. Both protocols control the same two axes, motion, position feedback and faults. The simulator package contains only Python code; run your C application separately.

## Run in WSL / Ubuntu

From this folder:

```bash
python3 run_simulator.py
```

The launcher uses `~/drive-sim-venv`, where this workspace's Linux dependencies are installed, and selects `drive_simulator/config.wsl.ini`. For a fresh installation:

```bash
python3 setup_simulator.py
python3 run_simulator.py
```

Select **Connection**, check the local address and peer, then click **Start Simulator**. With the current WSL setup, select **dummy0 / 169.254.214.170**. The simulator listens at `169.254.214.170:53011` and accepts requests from `169.254.214.171:53010`, matching the supplied C configuration. Both programs must use the same WSL network. The Python simulator does not create network interfaces or change their addresses.

The Linux profile resolves the address on the available virtual interface instead of requiring the old `veth0` name. If that address is missing, choose the correct adapter; the GUI will not silently substitute loopback.

For an explicit environment and profile:

```bash
source ~/drive-sim-venv/bin/activate
python drive_simulator/main.py --config drive_simulator/config.wsl.ini
```

`DRIVE_SIM_VENV` can select another environment directory. Windows uses `.venv` and `config.ini`; run `python setup_simulator.py` and `python run_simulator.py` from PowerShell. No shell scripts, C compiler or C test application are required.

The window has **Move screen**, **Minimize**, and **Maximize** buttons beside the status badge. Click **Move screen** to place the simulator on the next detected display; click it again to move back. This works when the second display is above, below, left, or right of the first. The window starts at a size that fits the primary display and is resized to fit the destination display. You can also drag from any of the four inside corners or the title bar. If **Move screen** is disabled, the app detects only one display; set the desktop display mode to **Extend** and reopen the simulator.

On WSLg, the GUI launcher selects Qt's X11 backend so **Move screen** can move the window between monitors. Close any already-running simulator window and relaunch it with `python3 run_simulator.py` to use the updated backend. An explicitly set `QT_QPA_PLATFORM` takes precedence; remove `QT_QPA_PLATFORM=wayland` if it was set for this app.

## CAN commands and live position

Enable **Connection > CAN over UDP**, then start the simulator. The WSL and virtual-adapter profiles use these endpoints on the existing virtual network:

| Protocol | Python simulator | C application |
|---|---|---|
| Modbus UDP | `169.254.214.170:53011` | `169.254.214.171:53010` |
| CAN over UDP | `169.254.214.170:53021` | `169.254.214.171:53020` |

The C application must bind its CAN socket to `.171:53020` before sending. The 16-byte CAN frame layout, IDs, byte order and payloads are specified in [CAN_PROTOCOL.md](CAN_PROTOCOL.md). `config.loopback.ini` keeps both protocols on `127.0.0.1` for local tests.

The C application's software CAN transport sends command 41 (angular speed/acceleration), command 40 (degree target), and position polls on RTR ID `0x201`. Axis position advances with the motion profile and appears live in **Drive Control**, **Drive Status**, and **Virtual Motion**. Drive Control also shows the CAN encoder counts returned to the C application. **Packet Monitor** shows CAN commands, replies and rejections alongside Modbus traffic.

Enable the drive and release its brakes through the C application's existing commands or **Drive Control > Power on** before moving. CAN uses axis 0=TILT and 1=PAN; positions are in drive coordinates. Reset, halt, emergency stop, motor off/on and abrupt stop are supported as described in the protocol document. The hardware-only ControlCAN library must be replaced by the C application's software UDP backend; this Python endpoint does not intercept physical USB driver calls.

GUI status meanings:

- **Interface UP:** the local network adapter is up.
- **UDP LISTENING:** the responder is running, waiting for valid requests.
- **UDP ACTIVE:** it recently processed valid requests from the configured peer. RX/TX counters show received packets and sent replies.
- **CAN WAITING:** enabled and listening, with no recent valid position poll/reply.
- **CAN UP:** a recognized position poll recently received a valid response. A missing peer becomes Stale after the configured timeout.

If UDP stays idle, compare the configured peer IP/port with **Last peer** and **Wrong peer** in Connection. Packet Monitor explains dropped and invalid requests.

## Build and run your C application in WSL

For the separate sibling C checkout that contains `config.realsim.ini` and the `realsim` Makefile target, open another WSL terminal:

```bash
cd "/mnt/d/C DRIVE in data/DRIVE_LCU_WCS_MQTT"
make realsim -j4
./bin/realsim/drive_control --config config.realsim.ini
```

`make realsim` selects the UDP ControlCAN backend and places the executable and its library in `bin/realsim`. Plain `make` selects the hardware backend. Start the Python simulator first. The C application's optional `--no-tui` flag uses scrolling logs; Ctrl+C stops it. This C checkout is not included in the Python simulator delivery.

## Simulated drive behavior

- Modbus FC03/04 reads, FC06 commands and FC10 parameter writes with CRC validation, signed parameter encoding, startup limit registers and atomic profile writes.
- Enable, disable, reset faults, halt, emergency stop, brake outputs, degree and linear moves, home and linear forward/reverse commands. Degree command register 458 matches the supplied config; 455 is selectable for the older profile.
- Independent PAN/TILT state, limits, position/velocity/acceleration displays, angular dials, manual controls, charts and CSV position export.
- Status and telemetry registers, bounded packet history, diagnostics, and configurable communication and drive faults.

Angular trajectories use the configured degree profile until CAN command 41 sets an angular profile. Modbus linear motion remains independent. Firmware metadata, current, bus voltage, RPM and Modbus absolute-count registers are configured fixtures; CAN encoder counts track simulated angular position. Home-offset writes are stored/read back; physical homing is not simulated. External digital I/O, IMU/stabilisation, WCS and MQTT services are not replaced. This is not a hardware-conformance claim.

## Headless mode and Python checks

```bash
python3 run_simulator.py --headless --duration 60
```

The development workspace retains Python tests and captured JSON wire vectors. No C capture executable or C test build is needed:

```bash
~/drive-sim-venv/bin/python -m pip install -r requirements-dev.txt
~/drive-sim-venv/bin/python -m pytest -q
```

Tests use temporary localhost ports and do not start the C software. The Windows virtual-adapter test is opt-in with `--virtual-adapter`. GUI tests render offscreen.

## Simulator-only delivery

`Virtual_Drive_Simulator.zip` contains only the Python simulator, Python setup/launch helpers, dependencies, configuration and this README. It excludes C sources, binaries, SDKs, test/demo clients, development tests/tools, old integration reports, logs and virtual environments.

The supplied ZIP and extracted source remain reference inputs in the development workspace and are excluded from delivery. To rebuild the simulator-only ZIP in the development workspace:

```bash
python3 drive_simulator/tools/build_delivery.py
```
