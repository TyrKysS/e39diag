# e39diag

[Česky](README.cs.md)

A diagnostic tool for the **BMW E39 530d** with the M57 engine. It talks to the control units over a K+DCAN cable and shows
live values of the engine, chassis and heating and the fault codes of the whole car in a web page, in English and Czech.
It runs on Windows, macOS and Linux and needs no BMW software or files.

![Live engine values](docs/engine.png)

## About

INPA is tied to Windows and shows most of its data in German. e39diag covers the basic diagnostic jobs without these limits.
The communication protocols, the decoding of the replies and all fault descriptions are the project's own.

It is a narrow tool, made for one car and checked on it: an E39 530d Touring built in 2002, 142 kW, manual gearbox, engine
control unit DDE 4.0. Other cars of the series can have other versions of the control units. The app recognises them and says
so instead of guessing.

## Features

- **Live values:** about 160 engine values, charts of actual against requested boost pressure, rail pressure and air mass.
- **Injection correction** for every cylinder.
- **Engine health:** pressures and corrections against rough limits, from live values or a recorded drive, the warm-up
  of the engine and a thermostat check.
- **Chassis:** steering angle from the DSC and from the sensor, wheel speeds, yaw rate, lateral acceleration, brake pressure
  and switches.
- **Heating:** temperatures of the heater cores and the cabin, water valves, auxiliary pump, flap positions.
- **Drive analysis:** looks in a recording for the cause of heating that stops at higher revs and of a low fuel feed pressure.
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

You need a K+DCAN cable with an FTDI chip and a switch that joins pins 7 and 8, and [uv](https://docs.astral.sh/uv/).

| System | Install uv |
|---|---|
| Windows | `winget install astral-sh.uv` |
| macOS | `brew install uv` |
| Linux | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

```bash
git clone https://github.com/TyrKysS/e39diag.git
cd e39diag
uv run e39diag app --sim    # try it with the simulator
uv run e39diag app --sim --fault flow   # the heating fails at high revs; also: control, flaps
```

Windows needs the FTDI driver, macOS and Linux bring their own. On Linux the user needs access to the serial port,
on Debian and Ubuntu that means the `dialout` group.

## Use

1. Set the switch of the cable so that pins 7 and 8 are joined. Connect it to the car and the computer.
2. Turn the ignition on and close any other program that uses the cable.
3. Start the app:

```bash
uv run e39diag app
```

The page opens at `http://127.0.0.1:8039`. On macOS the file `E39 Diag.command` starts it too. If there is no connection,
the page shows the likely cause.

**Injection correction.** The control unit reports the corrections only after the test on the *Cylinders* tab is started.
The test stores nothing and ends with the button or when the app is closed.

**Engine health.** The limits are a rough guide. They come from *M57 Fehlersuche* 3.09 (U. Sendrowski), not from BMW. A value is
judged only when its measuring condition is met. For the values from a drive, start recording before starting the engine,
drive with a stretch of full throttle, stop the recording and choose it as the data source. The thermostat check needs
a cold start and at least 5 minutes of driving after the temperature has settled.

**Drive analysis.** Start the recording on the *Heating* tab, drive with a warm engine and stay above 2,200 rpm for at least
10 seconds several times, with calmer driving in between. Leave the blower and the set temperature alone. For the feed pressure the
recording also needs idling, coasting and full throttle above 2,500 rpm. The result says where to look, it does not confirm a fault.
When the data is incomplete or does not fit together, the app says that the cause cannot be told.

**Clearing faults.** Available after reading the whole car, with the ignition on and the engine off. The previous state is
saved to `logs/cleared/`.

**Component test.** Needs the ignition on and the engine off. Every test ends by itself after a short time. For the lights,
the light switch must be off. If a unit does not confirm the end of a test, the app asks for the ignition to be switched off and on.

Everything is stored locally in the `logs/` folder: recordings, readings of the car, reports, test results and the communication
with the car. Nothing is sent anywhere.

### Command line

| Command | Purpose |
|---|---|
| `uv run e39diag ports` | list the serial ports |
| `uv run e39diag probe` | check the communication with the engine control unit |
| `uv run e39diag live --csv` | live values, recorded to CSV |
| `uv run e39diag faults` | faults of the engine |
| `uv run e39diag faults --all` | faults of the whole car |

`live` and `faults` take `--lang en` or `--lang cs`.

## What has been checked on the car

The app decodes the replies with its own code. It gives the same results as BMW's own programs over about 76,000 replies,
including the stored replies of the car. It was tried on the car on 27 December 2026 with the engine off, including reading and
clearing faults and live values. With the engine running, live values were checked only with the previous version, which decoded
the replies with BMW's files.

| Area | State |
|---|---|
| Faults of the engine | checked, the codes match INPA |
| Faults of the whole car | checked, 10 units answered |
| Live engine values and recording | checked, 61 minutes of driving without a gap over 2 s |
| Live values compared with INPA | not checked |
| Injection correction | checked |
| Engine health and warm-up | checked on a drive; the rail pressure while starting was not caught |
| Chassis | checked with the engine off |
| Heating | **simulator only** |
| Drive analysis | feed pressure on a recorded drive; heating **simulator only** |
| Clearing faults | checked in 7 units |
| Component test | checked; the climate display does not react, the rear window heating was not tried |
| Windows 11 | checked |
| macOS | checked |
| Linux | **not checked on a car**, only the automatic tests |

## Limits

- Supported versions: engine `DDE40KW0`, `DSC57`, airbag `MRS4`, cluster `KOMBI39C`, lights `LCM_III`, `EWS3`, body `ZKE3`, climate
  control `IHKA39_5`, steering angle sensor `LWS5_1B`, steering wheel buttons `MFL2`. Other units are reported as not supported.
- Faults of the airbag can be read but not cleared.
- Live values refresh about three times a second.
- Some requests get damaged on the line while the whole car is read. The app repeats them; the cause is not known yet.
- The test of the climate display has no effect on the car, although the unit confirms the commands.
- There is no coding and no programming of control units.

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

Protocols, timing and safety rules are in the [technical notes](docs/TECHNIKA.md), in Czech.

## Licence and disclaimer

[GPL-3.0](LICENSE). The software comes without any warranty. Clearing faults changes the memory of the control units. The driver
must not operate the app while driving.

The project is not connected with BMW AG. BMW, INPA and EDIABAS belong to their owners.
