# e39diag

[Česky](README.cs.md)

A diagnostic tool for the **BMW E39 530d** with the M57 engine. It reads live values and the fault codes of the whole car over
a K+DCAN cable and shows them in a web page, in English and Czech. It needs no BMW software or files.

**Developed and tested on a BMW E39 530d Touring, 142 kW, manual gearbox.**

![Live engine values](docs/engine.png)

## At a glance

| | |
|---|---|
| Car | BMW E39 530d, engine M57, control unit DDE 4.0 ([supported versions](#limits)) |
| Runs on | Windows, macOS, Linux |
| You need | a K+DCAN cable with an FTDI chip and a switch for pins 7 and 8, and [uv](https://docs.astral.sh/uv/) |
| Without a car | a built-in simulator |
| Languages | English; Czech with the button at the top right |
| Your data | stays on your computer, nothing is sent anywhere |
| Price | free, open source ([GPL-3.0](LICENSE)) |
| State | works on the car above, other cars have not been tried ([details](#what-has-been-checked)) |

## Contents

[Features](#features) · [Installation](#installation) · [Quick start](#quick-start) · [What has been checked](#what-has-been-checked) ·
[Limits](#limits) · [Reporting a problem](#reporting-a-problem) · [Development](#development) · [Licence](#licence-and-disclaimer)

More: [user guide](docs/GUIDE.md) · [technical notes](docs/TECHNIKA.md) (in Czech)

## Features

- **Live values:** about 160 engine values, charts of actual against requested boost pressure, rail pressure and air mass.
- **Injection correction** for every cylinder.
- **Engine health:** pressures and corrections against rough limits, from live values or a recorded drive, the warm-up
  of the engine and a thermostat check.
- **Chassis:** steering angle from the DSC and from the sensor, wheel speeds, yaw rate, lateral acceleration, brake pressure
  and switches.
- **Heating:** temperatures of the heater cores and the cabin, water valves, auxiliary pump, flap positions.
- **Drive analysis:** evaluates the heating and the fuel feed pressure from a recorded drive and hints where to look for a cause.
- **Faults of the whole car:** engine, ABS/DSC, airbag, instrument cluster, lights, immobiliser, body, climate control,
  steering angle sensor and steering wheel buttons, with the state, the count and the stored conditions where the unit has them.
- **Clearing faults** in chosen units, with a confirmation, a backup of the previous state and a second reading.
- **Component test:** gauges, gong, climate display and flaps, rear window heating, washers, tailgate and its window
  on the Touring, exterior lights one by one.
- **Comparison of two readings** of the car, and a **report** in HTML for printing or saving as PDF.
- **Recording** to CSV with a viewer in the app.
- **Simulator** of the car, to try everything without a cable.

| Fault codes | Heating |
|---|---|
| ![Fault codes](docs/faults.png) | ![Heating](docs/heating.png) |
| **Chassis** | **Engine health** |
| ![Chassis](docs/chassis.png) | ![Engine health](docs/health.png) |
| **Injection correction** | **Component test** |
| ![Injection correction by cylinder](docs/cylinders.png) | ![Component test](docs/components.png) |

All pictures come from the simulator, their values are invented.

## Installation

| System | Install uv |
|---|---|
| Windows | `winget install astral-sh.uv` |
| macOS | `brew install uv` |
| Linux | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

```bash
git clone https://github.com/TyrKysS/e39diag.git
cd e39diag
uv run e39diag app --sim    # try it with the simulator
```

Windows needs the FTDI driver, macOS and Linux bring their own. On Linux the user needs access to the serial port,
on Debian and Ubuntu that means the `dialout` group.

## Quick start

1. Set the switch of the cable so that pins 7 and 8 are joined. Connect it to the car and the computer.
2. Turn the ignition on and close any other program that uses the cable.
3. Start the app with `uv run e39diag app`. On macOS the file `E39 Diag.command` starts it too.

The page opens at `http://127.0.0.1:8039`. If there is no connection, it shows the likely cause.
The [user guide](docs/GUIDE.md) describes every tab, the stored files and the command line.

## What has been checked

The app decodes the replies with its own code. It gives the same results as BMW's own programs over about 76,000 replies. On the car
this code was tried with the engine off. With the engine running, live values were checked with an earlier version, which decoded the
replies with BMW's files.

| Area | State |
|---|---|
| Faults of the engine | checked, the codes match INPA |
| Faults of the whole car | checked, 10 units answered |
| Clearing faults | checked in 7 units |
| Live engine values and recording | checked, also while driving; not compared with INPA |
| Injection correction | checked |
| Engine health and warm-up | checked, except the rail pressure while starting |
| Chassis | checked with the engine off |
| Heating | the values were not compared with the real state |
| Drive analysis | feed pressure checked on a recorded drive, heating only in the simulator |
| Component test | checked; the climate display does not react, the rear window heating was not tried |
| Windows 11, macOS | checked |
| Linux | not checked on a car, only the automatic tests |

## Limits

- Supported versions: engine `DDE40KW0`, `DSC57`, airbag `MRS4`, cluster `KOMBI39C`, lights `LCM_III`, `EWS3`, body `ZKE3`, climate
  control `IHKA39_5`, steering angle sensor `LWS5_1B`, steering wheel buttons `MFL2`. Other units are reported as not supported.
- Faults of the airbag can be read but not cleared.
- Live values refresh about three times a second.
- Some requests get damaged on the line while the whole car is read. The app repeats them; the cause is not known yet.
- The test of the climate display has no effect on the car, although the unit confirms the commands.
- There is no coding and no programming of control units.

## Reporting a problem

Open an [issue](https://github.com/TyrKysS/e39diag/issues/new/choose) and fill in the short form, in English or Czech. Results from
another E39 530d are welcome too, also when everything works. This is a spare-time project, so an answer may take a while.

## Development

Python with FastAPI and pyserial, JavaScript without a framework.

```bash
uv run pytest
```

| Module | Purpose |
|---|---|
| `transport.py`, `kwp.py`, `ds2.py` | serial line, protocols KWP2000\* and DS2 |
| `dde.py`, `modules.py` | engine control unit, other control units |
| `decode.py`, `data/` | meaning of the replies, texts of values and faults |
| `chassis.py`, `components.py` | live values of the chassis and heating, component test |
| `health.py`, `drive.py` | engine health, drive analysis |
| `compare.py`, `report.py` | comparison of two readings, report |
| `session.py`, `web.py`, `static/` | connection, API and web page |
| `sim.py` | simulator |

`tools/compare_bmw.py` compares the decoding with BMW's programs. It is meant for development, needs the files of an EDIABAS
installation and is not used by the app. The project contains no BMW files or texts; the behaviour of the instructions in
those files was checked against [EdiabasLib](https://github.com/uholeschak/ediabaslib).

## Licence and disclaimer

[GPL-3.0](LICENSE). The software comes without any warranty. Clearing faults changes the memory of the control units. The driver
must not operate the app while driving.

The project is not connected with BMW AG. BMW, INPA and EDIABAS belong to their owners.
