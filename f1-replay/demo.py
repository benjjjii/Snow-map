"""Made-up races shaped like FastF1 sessions, for the demo mode and the tests.

Nothing here is a real result: drivers and teams are invented.
"""
from types import SimpleNamespace

import numpy as np
import pandas as pd

COLOURS = ["2F6BD8", "D33A2C", "1E9E8A", "F08A24", "1F6F54", "E667A8", "5B8DEF", "8C9196", "3FB34F", "7A4FC9"]


def _track(frac):
    a = 2 * np.pi * np.asarray(frac)
    r = 620 + 150 * np.cos(2 * a + 0.6) + 90 * np.sin(3 * a) + 45 * np.cos(5 * a)
    return r * np.cos(a) * 1.5 + 300, r * np.sin(a) - 200


def make_session(laps=20, incident=False, seed=1, cars=20):
    """incident=True adds a safety car, then a red flag with a ten-minute stop."""
    rng = np.random.default_rng(seed)
    start = 3600.0          # session clock at lights out
    td = lambda s: pd.to_timedelta(s, unit="s")
    sc_laps = range(6, 9) if incident else ()
    red_lap = 12 if incident else None
    numbers = [str(i + 1) for i in range(cars)]
    pace = 80 + np.arange(cars) * 0.09
    cross = {n: [0.0] for n in numbers}
    retire = {numbers[7]: 6} if incident else {numbers[15]: 9}    # completed laps before stopping
    stops = {n: int(rng.integers(laps // 3, 2 * laps // 3)) for n in numbers}

    for lap in range(1, laps + 1):
        now = {}
        for i, n in enumerate(numbers):
            if len(cross[n]) < lap or (n in retire and lap > retire[n]):
                continue
            base = pace[i] + rng.normal(0, 0.35) + (4 + i * 0.35 if lap == 1 else 0)
            base += 21 if lap == stops[n] + 1 else 0
            now[n] = cross[n][-1] + base
        order = sorted(now, key=now.get)
        if lap in sc_laps:
            lead = min(cross[n][-1] for n in order) + 120
            now = {n: max(lead + j * 1.3, cross[n][-1] + 85) for j, n in enumerate(order)}
        if red_lap and lap == red_lap + 1:
            restart = max(cross[n][-1] for n in order) + 600
            order = sorted(order, key=lambda n: cross[n][-1])
            now = {n: restart + 88 + j * 0.9 for j, n in enumerate(order)}
        if lap > 1 and lap == laps:     # lapped cars stop when the winner has finished
            flag = min(now.values())
            now = {n: t for n, t in now.items() if cross[n][-1] < flag}
        for n, t in now.items():
            cross[n].append(t)

    end = max(c[-1] for c in cross.values()) + 60
    rows, pos_data, car_data = [], {}, {}
    for i, n in enumerate(numbers):
        c = np.array(cross[n])
        t = np.cumsum(rng.uniform(0.15, 0.3, int((end + 120) / 0.2))) - 60
        t = t[t < end]
        if i == 3:                      # a five-second drop-out
            t = t[(t < 300) | (t > 305)]
        k = np.clip(np.searchsorted(c, t, side="right") - 1, 0, None)
        length = np.append(np.diff(c), pace[i])
        u = np.clip((t - c[k]) / length[k], 0, None)
        for lap in range(1, len(c)):    # parked in the pit lane after the line
            in_lap = k == lap
            if red_lap and lap == red_lap:
                park = max(0.0, 1 - 88 / length[lap])
                u[in_lap] = np.where(u[in_lap] < park, 0.004, 0.004 + (u[in_lap] - park) / (1 - park) * 0.996)
            elif lap == stops[n] and lap < len(c) - 1:
                u[in_lap] = np.where(u[in_lap] < 0.2, u[in_lap] * 0.1, 0.02 + (u[in_lap] - 0.2) / 0.8 * 0.98)
        slot = -(i + 1) * 0.0025        # grid position behind the line
        first = k == 0
        u[first] = slot + np.clip(u[first], 0, 1) * (1 - slot)
        u[t < 0] = slot
        if n in retire:
            u = np.where(k == len(c) - 1, np.minimum(u, 0.4), u)
        u = u + 0.02 * np.sin(2 * np.pi * u) * (u > 0) * (u < 1)
        x, y = _track(u)
        sess = td(start + t)
        pos_data[n] = pd.DataFrame({"SessionTime": sess, "X": np.round(x * 10), "Y": np.round(y * 10)})
        speed = np.clip(np.gradient(u + k, t) * 5200 * 3.6, 0, 340)
        car_data[n] = pd.DataFrame({
            "SessionTime": sess, "Speed": speed, "nGear": np.clip(speed // 42 + 1, 1, 8).astype(int),
            "Throttle": np.clip(speed / 3, 0, 100), "Brake": np.gradient(speed) < -3})

        for lap in range(1, len(c) + (n in retire)):
            done = lap < len(c)
            stop_in = (lap == stops[n] or lap == red_lap) and lap < len(c) - 1
            stop_out = lap > 1 and (lap - 1 == stops[n] or lap - 1 == red_lap) and done
            leave = (c[lap] - 82 if lap - 1 == red_lap else c[lap - 1] + 20) if stop_out else np.nan
            rows.append({
                "DriverNumber": n, "LapNumber": float(lap),
                "LapStartTime": td(start + c[lap - 1]),
                "Time": td(start + (c[lap] if done else c[-1] + 40)),
                "LapTime": td(c[lap] - c[lap - 1]) if done else pd.NaT,
                "PitInTime": td(start + c[lap] - 4) if stop_in else pd.NaT,
                "PitOutTime": td(start + leave) if stop_out else pd.NaT,
                "Compound": "MEDIUM" if lap <= stops[n] else "HARD", "FastF1Generated": not done})
    frame = pd.DataFrame(rows)
    frame["Position"] = frame[~frame["FastF1Generated"]].groupby("LapNumber")["Time"].rank()

    status = [(-600, "1")]
    if incident:
        lead = lambda lap: min(c[lap] for c in cross.values() if len(c) > lap)
        status += [(lead(5) + 20, "2"), (lead(5) + 30, "4"), (lead(8), "1"), (lead(11) + 30, "5"),
                   (max(c[12] for c in cross.values() if len(c) > 13) + 600, "1"),
                   (lead(15), "6"), (lead(15) + 50, "7"), (lead(15) + 60, "1")]
    final = sorted(numbers, key=lambda n: (-(len(cross[n]) - 1), cross[n][-1]))
    results = pd.DataFrame([{
        "DriverNumber": n, "Abbreviation": "D%02d" % (int(n)), "FullName": f"Demo Driver {n}",
        "TeamName": f"Demo Team {(int(n) - 1) // 2 + 1}", "TeamColor": COLOURS[(int(n) - 1) // 2 % 10],
        "Position": float(p + 1)} for p, n in enumerate(final)])
    return SimpleNamespace(
        laps=frame, pos_data=pos_data, car_data=car_data, results=results, total_laps=laps,
        session_start_time=td(start),
        track_status=pd.DataFrame({"Time": [td(start + t) for t, _ in status], "Status": [s for _, s in status]}))


DEMO_RACES = {1: ("Demo race: dry", dict(laps=20)), 2: ("Demo race: safety car and red flag", dict(laps=20, incident=True, seed=2))}
