# F1 race replay

Replays a recorded Grand Prix on one screen: cars on a track map, the running order, and controls for speed and for jumping to any moment. Covers races from 2018 onwards, for one user on a desktop or tablet browser.

## Run

Needs Python 3.10 or later.

```sh
cd f1-replay
pip install -r requirements.txt
python server.py
```

Open http://127.0.0.1:8018 and pick a season and race. The first load of a race downloads its data and can take a few minutes. After that it opens from `data/` with no download.

`python server.py --demo` adds two made-up races, which work offline.

## Which races work

- **2021 and 2022:** no account needed. FastF1 falls back to its public mirror.
- **Other seasons:** FastF1 needs an active F1 TV subscription. Set `F1_USERNAME` and `F1_PASSWORD` to your own login before starting the server. This route has not been tested yet.

## Controls

- **Space:** play or pause
- **Left and right arrows:** skip 10 seconds
- **Jump to:** a race time (`h:mm:ss`) or a lap number
- **Click a driver or a dot:** highlight the car and show speed, gear, throttle and brake

## How it works

- `process.py` turns a [FastF1](https://docs.fastf1.dev/) session into one race file, with every car on a shared clock at 5 samples a second.
- `server.py` serves the page, loads races and keeps the processed files.
- `static/replay.js` works out the whole screen from the race time alone. `static/app.js` draws it.

Order between lap ends is an estimate from distance covered. It is exact at each line crossing. A car's dot fades when its position was not recorded for more than 2 seconds.

## Test

```sh
pip install pytest
python -m pytest tests                                  # needs Node
node tests/check_race.mjs data/races/2021-07.f1r        # check a real, processed race
```
