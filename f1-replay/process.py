"""Turn a loaded FastF1 race session into one compact race file.

File layout (gzipped): b"F1R1", uint32 header length, JSON header padded to a
multiple of 8 bytes, then one little-endian block per car holding, for n samples:
  int16 x, int16 y, int16 lap fraction, uint16 speed, uint8 throttle,
  uint8 gear + 16 * brake
All times are seconds since the start of lap 1.
"""
import gzip
import json
import struct

import numpy as np
import pandas as pd

HZ = 5
FRAC = 20000        # int16 units per lap
MAX_GAP = 2.0       # seconds between position records before a dot is faded
TYRES = {"SOFT": "S", "MEDIUM": "M", "HARD": "H", "INTERMEDIATE": "I", "WET": "W",
         "SUPERSOFT": "SS", "ULTRASOFT": "US", "HYPERSOFT": "HS"}
TRACK_STATUS = {"1": "green", "2": "yellow", "4": "sc", "5": "red", "6": "vsc", "7": "vsc"}


class NoUsableData(Exception):
    """The race lacks the timing or position data a replay needs."""


def _secs(series, t0):
    return pd.to_timedelta(series).dt.total_seconds().to_numpy(dtype=float) - t0


def _text(value, default=""):
    return default if value is None or pd.isna(value) or value == "" else str(value)


def _crossings(laps, t0):
    """Times the car completed each lap; index 0 is the race start."""
    laps = laps.sort_values("LapNumber")
    ends = _secs(laps["Time"], t0)
    starts = _secs(laps["LapStartTime"], t0)
    generated = laps["FastF1Generated"].fillna(False).to_numpy(dtype=bool)
    n = len(ends)
    # A trailing lap with no end time, or an end time FastF1 made up, was not completed.
    while n and (np.isnan(ends[n - 1]) or generated[n - 1]):
        n -= 1
    numbers = laps["LapNumber"].to_numpy(dtype=int)[:n]
    if not n:
        return [0.0]
    out = np.full(numbers.max() + 1, np.nan)
    out[0] = 0.0
    out[numbers] = ends[:n]
    for num, start in zip(numbers[1:], starts[1:n]):
        if np.isnan(out[num - 1]):
            out[num - 1] = start
    idx = np.arange(len(out))
    ok = ~np.isnan(out)
    out = np.interp(idx, idx[ok], out[ok])
    return np.round(np.maximum.accumulate(out), 3).tolist()


def _resample_position(pos, t0, grid):
    """x and y in metres on the shared clock, plus the periods with no records."""
    if pos is None or not len(pos):
        return None
    t = _secs(pos["SessionTime"], t0)
    x = pos["X"].to_numpy(dtype=float) / 10
    y = pos["Y"].to_numpy(dtype=float) / 10
    ok = np.isfinite(t) & np.isfinite(x) & np.isfinite(y) & ((x != 0) | (y != 0))
    if ok.sum() < 2:
        return None
    t, x, y = t[ok], x[ok], y[ok]
    edges = np.concatenate([[min(0, t[0])], t, [max(grid[-1], t[-1])]])
    wide = np.flatnonzero(np.diff(edges) > MAX_GAP)
    gaps = [[round(max(0.0, edges[i]), 1), round(edges[i + 1], 1)]
            for i in wide if edges[i + 1] > 0 and edges[i] < grid[-1]]
    return np.interp(grid, t, x), np.interp(grid, t, y), gaps, float(t[-1])


def _travelled(x, y):
    step = np.hypot(np.diff(x), np.diff(y))
    step[step < 0.2] = 0    # position jitter of a parked car
    return np.concatenate([[0.0], np.cumsum(step)])


def _lap_fraction(grid, cross, dist, lap_length):
    """Share of the current lap covered: distance based, exact at each line crossing."""
    c = np.asarray(cross)
    k = np.clip(np.searchsorted(c, grid, side="right") - 1, 0, None)
    done = len(c) - 1
    if dist is None:
        typical = np.median(np.diff(c)) if done else 90.0
        length = np.append(np.diff(c), typical)
        frac = (grid - c[k]) / np.maximum(length[k], 1e-6)
    else:
        at = np.interp(c, grid, dist)
        length = np.append(np.diff(at), lap_length)
        bad = length < lap_length * 0.2
        frac = (dist - at[k]) / np.where(bad, lap_length, length)[k]
        if done:
            # Lap 1 is measured back from the line, which keeps the grid order.
            first = k == 0
            frac[first] = 1 - (at[1] - dist[first]) / lap_length
    frac = np.clip(frac, -1.0, 0.9999)
    for lap in np.unique(k):
        m = k == lap
        frac[m] = np.maximum.accumulate(frac[m])
    return np.round(frac * FRAC).astype("<i2")


def _retired_at(grid, last_cross, xy, data_end, end):
    """First moment after the last completed lap that the car stays put for 20 s."""
    if xy is None:
        return last_cross
    i0 = int(np.ceil(last_cross * HZ))
    w = 20 * HZ
    x, y = xy
    if i0 + w < len(grid):
        i = np.arange(i0, len(grid) - w)
        still = (np.hypot(x[i + w] - x[i], y[i + w] - y[i]) < 15) & \
                (np.hypot(x[i + w // 2] - x[i], y[i + w // 2] - y[i]) < 15)
        if still.any():
            return float(grid[i[np.argmax(still)]])
    return float(min(max(data_end, last_cross), end))


def _merge_status(track_status, t0, end):
    out = []
    for t, code in zip(_secs(track_status["Time"], t0), track_status["Status"].astype(str)):
        state = TRACK_STATUS.get(code)
        if state is None or t >= end:
            continue
        t = round(max(0.0, t), 1)
        if out and out[-1][0] == t:
            out.pop()
        if not out or out[-1][1] != state:
            out.append([t, state])
    if not out or out[0][0] > 0:
        out.insert(0, [0.0, "green"])
    return out


def _outline(laps, pos_data, t0):
    """Trace the quickest clean lap that has complete position data."""
    clean = laps[laps["LapTime"].notna() & laps["PitInTime"].isna()
                 & laps["PitOutTime"].isna() & laps["LapStartTime"].notna()]
    for _, lap in clean.sort_values("LapTime").head(40).iterrows():
        pos = pos_data.get(lap["DriverNumber"])
        if pos is None:
            continue
        t = _secs(pos["SessionTime"], t0)
        a, b = lap["LapStartTime"].total_seconds() - t0, lap["Time"].total_seconds() - t0
        x, y = pos["X"].to_numpy(dtype=float) / 10, pos["Y"].to_numpy(dtype=float) / 10
        m = (t >= a) & (t <= b) & ((x != 0) | (y != 0))
        if m.sum() > 50 and np.diff(t[m]).max() < 1.0:
            return np.round(np.column_stack([x[m], y[m]]), 1).tolist()
    return None


def build_race(session, meta):
    """Return the gzipped race file for a loaded race session."""
    try:
        laps, pos_data, results = session.laps, session.pos_data, session.results
        start, status = session.session_start_time, session.track_status
    except Exception as exc:  # FastF1 raises DataNotLoadedError when a feed is absent
        raise NoUsableData("Its timing or position data could not be downloaded.") from exc
    if laps is None or not len(laps) or not pos_data:
        raise NoUsableData("Its timing or position data could not be downloaded.")
    if start is None or pd.isna(start):
        start = laps.loc[laps["LapNumber"] == 1, "LapStartTime"].min()
    if pd.isna(start):
        raise NoUsableData("The start time of this race was not recorded.")
    t0 = start.total_seconds()

    numbers = [str(n) for n in results["DriverNumber"]]
    cross = {n: _crossings(laps[laps["DriverNumber"] == n], t0) for n in numbers}
    race_laps = max((len(c) - 1 for c in cross.values()), default=0)
    if race_laps < 1:
        raise NoUsableData("No completed laps were recorded for this race.")
    flag = min(c[race_laps] for c in cross.values() if len(c) > race_laps)
    finished = {n for n, c in cross.items() if len(c) > 1 and c[-1] >= flag}
    end = max(cross[n][-1] for n in finished)

    outline = _outline(laps, pos_data, t0)
    if outline is None:
        raise NoUsableData("No complete lap of position data was recorded, so there is no track map.")
    grid = np.arange(int(np.ceil(end * HZ)) + 1) / HZ
    car_data = getattr(session, "car_data", None) or {}

    tracks = {n: _resample_position(pos_data.get(n), t0, grid) for n in numbers}
    dist = {n: _travelled(p[0], p[1]) if p else None for n, p in tracks.items()}
    lengths = [d for n in numbers if dist[n] is not None
               for d in np.diff(np.interp(cross[n], grid, dist[n]))[1:]]
    o = np.array(outline)
    lap_length = float(np.median(lengths)) if lengths else \
        float(np.hypot(*np.diff(o, axis=0).T).sum())

    reach = max([np.abs(o).max()] + [np.abs(a).max() for p in tracks.values() if p for a in p[:2]])
    scale = max(0.1, reach / 32000)     # metres per int16 unit
    drivers, blocks, positions = [], [], {}
    for (_, row), n in zip(results.iterrows(), numbers):
        p, c = tracks[n], cross[n]
        mine = laps[laps["DriverNumber"] == n].sort_values("LapNumber")
        out_at = None if n in finished else round(
            _retired_at(grid, c[-1], p[:2] if p else None, p[3] if p else 0, end), 1)

        tyres = []
        for lap, compound in zip(mine["LapNumber"].astype(int), mine["Compound"]):
            letter = TYRES.get(_text(compound).upper(), "?")
            if lap - 1 < len(c) and (not tyres or tyres[-1][1] != letter):
                tyres.append([c[lap - 1], letter])
        ins, outs = _secs(mine["PitInTime"], t0), _secs(mine["PitOutTime"], t0)
        outs = outs[~np.isnan(outs)]
        pits = []
        for t in ins[~np.isnan(ins)]:
            later = outs[outs > t]
            pits.append([round(t, 1), round(float(later[0]), 1) if len(later) else round(end, 1)])

        colour = _text(row.get("TeamColor"), "888888").lstrip("#")
        drivers.append({
            "number": n, "code": _text(row.get("Abbreviation"), n),
            "name": _text(row.get("FullName"), n), "team": _text(row.get("TeamName")),
            "colour": "#" + colour, "cross": c, "finished": n in finished, "retired": out_at,
            "tyres": tyres, "pits": pits, "gaps": p[2] if p else [], "hasPosition": p is not None,
        })
        positions[n] = [[int(lap), int(pos)] for lap, pos in zip(mine["LapNumber"], mine["Position"])
                        if not pd.isna(pos) and lap < len(c)]

        zero = np.zeros(len(grid))
        x, y = (p[0], p[1]) if p else (zero, zero)
        blocks += [np.round(x / scale).astype("<i2"), np.round(y / scale).astype("<i2"),
                   _lap_fraction(grid, c, dist[n], lap_length)]
        car = car_data.get(n)
        if car is not None and len(car):
            t = _secs(car["SessionTime"], t0)
            nearest = np.clip(np.searchsorted(t, grid), 0, len(t) - 1)
            speed = np.interp(grid, t, car["Speed"].to_numpy(dtype=float))
            throttle = np.clip(np.interp(grid, t, car["Throttle"].to_numpy(dtype=float)), 0, 100)
            gear = np.clip(car["nGear"].to_numpy(dtype=int)[nearest], 0, 15)
            brake = car["Brake"].to_numpy(dtype=bool)[nearest]
            drivers[-1]["hasTelemetry"] = True
        else:
            speed, throttle, gear, brake = zero, zero, zero.astype(int), zero.astype(bool)
            drivers[-1]["hasTelemetry"] = False
        blocks += [np.round(speed).astype("<u2"), np.round(throttle).astype("u1"),
                   (gear + 16 * brake).astype("u1")]

    total = getattr(session, "total_laps", None)
    header = {**meta, "hz": HZ, "samples": len(grid), "scale": scale, "end": round(end, 3),
              "laps": race_laps, "scheduledLaps": int(total) if total else race_laps,
              "outline": outline, "status": _merge_status(status, t0, end),
              "drivers": drivers, "lapPositions": positions}
    head = json.dumps(header, separators=(",", ":"), allow_nan=False).encode()
    head += b" " * (-(8 + len(head)) % 8)
    raw = b"F1R1" + struct.pack("<I", len(head)) + head + b"".join(b.tobytes() for b in blocks)
    return gzip.compress(raw, 6)
