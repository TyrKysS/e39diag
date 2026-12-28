# User guide

[Česky](NAVOD.md) · [Back to the README](../README.md)

## Injection correction

The control unit reports the corrections only after the test on the *Cylinders* tab is started. The test stores nothing and ends
with the button or when the app is closed.

## Engine health

The limits are a rough guide. They come from *M57 Fehlersuche* 3.09 (U. Sendrowski), not from BMW. A value is judged only when its
measuring condition is met. Values at idle are judged live, values from a drive from a recording:

1. Turn the ignition on, open the *Engine health* tab and press *Record* before starting the engine.
2. Start the engine. Once it is warm, let it idle and start the test on the *Cylinders* tab; the recording goes on.
3. Drive with a stretch of full throttle. A passenger operates the app.
4. Stop the recording and choose it as the data source.

The thermostat check needs a cold start and at least 5 minutes of driving after the temperature has settled. The app keeps the
computer awake, but the lid has to stay open.

## Chassis and heating

Both tabs only read. While one of them is open, only a few values are read from the engine. A recording started there holds the
values of that tab.

## Drive analysis

Judges a chosen recording and does not talk to the car. The result says where to look, it does not confirm a fault.

1. Start the recording on the *Heating* tab. It also holds the feed pressure and the pedal, so one recording serves both parts.
2. With a warm engine stay above 2,200 rpm for at least 10 seconds several times, with calmer driving in between. Leave the blower
   and the set temperature alone.
3. For the feed pressure the recording also needs idling, coasting and full throttle above 2,500 rpm.

When the data is incomplete or does not fit together, the app says that the cause cannot be told.

## Clearing faults

Available after reading the whole car, with the ignition on and the engine off. It covers the ticked units; if none is ticked, all
supported units with a stored fault. The previous state is saved to `logs/cleared/`.

## Component test

Needs the ignition on and the engine off. Every test ends by itself after a short time and can be stopped. For the lights, the light
switch must be off. If a unit does not confirm the end of a test, the app asks for the ignition to be switched off and on.

## Comparison and report

The *Faults* tab compares two saved readings of the whole car, for example before and after a drive. The *Report* button turns the
last reading into a page for printing or saving as PDF.

## Stored files

| Folder | Content |
|---|---|
| `logs/recordings/` | live values as CSV |
| `logs/scans/` | readings of the whole car |
| `logs/cleared/` | the state before clearing and the result |
| `logs/tests/` | results of the component test |
| `logs/reports/` | reports |
| `logs/comm/` | communication with the car while reading, clearing and testing |

Data from the simulator goes to `logs/recordings/simulator/`.

## Command line

| Command | Purpose |
|---|---|
| `uv run e39diag ports` | list the serial ports |
| `uv run e39diag probe` | check the communication with the engine control unit |
| `uv run e39diag live --csv` | live values, recorded to CSV |
| `uv run e39diag faults` | faults of the engine |
| `uv run e39diag faults --all` | faults of the whole car |

`live` and `faults` take `--lang en` or `--lang cs`.

## Simulator

`uv run e39diag app --sim` needs no cable. `--fault flow`, `--fault control` or `--fault flaps` simulates a drive with a heating fault,
to try the drive analysis.
