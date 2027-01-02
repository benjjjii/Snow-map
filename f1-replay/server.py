"""Local web server for the race replay. Run: python server.py [--demo]"""
import argparse
import datetime as dt
import json
import logging
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from process import NoUsableData, build_race

HERE = Path(__file__).parent
DATA = Path(os.environ.get("F1_REPLAY_DATA", HERE / "data"))
STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/replay.js": ("replay.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
FIRST_SEASON = 2018
MIRRORED = (2021, 2022)     # seasons on FastF1's public mirror, which needs no sign-in
DEMO = False

# FastF1 log messages, in the order they appear, mapped to a share of the load.
STAGES = [("Fetching driver list", 5, "Loading drivers"), ("Fetching timing data", 10, "Downloading lap times"),
          ("Parsing timing data", 20, "Reading lap times"), ("Fetching car data", 35, "Downloading telemetry"),
          ("Parsing car data", 50, "Reading telemetry"), ("Fetching position data", 60, "Downloading car positions"),
          ("Parsing position data", 72, "Reading car positions"), ("Finished loading", 85, "Building the replay")]

jobs, jobs_lock, load_lock = {}, threading.Lock(), threading.Lock()


def race_path(year, rnd):
    return DATA / "races" / f"{year}-{rnd:02d}.f1r"


def fastf1_module():
    import fastf1
    cache = DATA / "fastf1-cache"
    cache.mkdir(parents=True, exist_ok=True)
    fastf1.Cache.enable_cache(str(cache))
    return fastf1


def list_races(year):
    """The season calendar. Falls back to processed races if the source is down."""
    if year == 0:
        from demo import DEMO_RACES
        return {"races": [{"round": r, "name": name, "date": "", "ready": race_path(0, r).exists()}
                          for r, (name, _) in DEMO_RACES.items()]}
    index = DATA / "calendar" / f"{year}.json"
    note = None
    today = dt.date.today().isoformat()
    try:
        schedule = fastf1_module().get_event_schedule(year, include_testing=False)
        races = [{"round": int(e.RoundNumber), "name": e.EventName, "date": e.EventDate.date().isoformat()}
                 for e in schedule.itertuples()]
        if not races:
            raise ValueError("empty calendar")
        index.parent.mkdir(parents=True, exist_ok=True)
        index.write_text(json.dumps(races))
    except Exception:
        logging.exception("calendar for %s failed", year)
        note = "The race calendar could not be refreshed. Races you have already opened still play."
        races = json.loads(index.read_text()) if index.exists() else []
        known = {r["round"] for r in races}
        for f in sorted((DATA / "races").glob(f"{year}-*.f1r")):
            rnd = int(f.stem.split("-")[1])
            if rnd not in known:
                races.append({"round": rnd, "name": f"Round {rnd}", "date": ""})
    races = [r for r in races if r["date"] <= today]
    for r in races:
        r["ready"] = race_path(year, r["round"]).exists()
    return {"races": races, "note": note}


class Progress(logging.Handler):
    def __init__(self, job):
        super().__init__(logging.INFO)
        self.job = job

    def emit(self, record):
        text = record.getMessage()
        for key, percent, label in STAGES:
            if key in text:
                self.job.update(percent=max(percent, self.job["percent"]), message=label)


def process_race(year, rnd, job):
    if year == 0:
        from demo import DEMO_RACES, make_session
        name, options = DEMO_RACES[rnd]
        job.update(percent=40, message="Inventing a race")
        return build_race(make_session(**options), {"year": 0, "round": rnd, "name": name, "date": "", "demo": True})
    fastf1 = fastf1_module()
    handler, logger = Progress(job), logging.getLogger("fastf1")
    logger.addHandler(handler)
    try:
        session = fastf1.get_session(year, rnd, "R")
        session.load(laps=True, telemetry=True, weather=False, messages=True)
    finally:
        logger.removeHandler(handler)
    job.update(percent=85, message="Building the replay")
    return build_race(session, {"year": year, "round": rnd, "name": session.event["EventName"],
                                "date": session.event["EventDate"].date().isoformat(), "demo": False})


def run_job(year, rnd, job):
    try:
        with load_lock:     # one at a time: FastF1 loads are heavy, and its log is shared
            data = process_race(year, rnd, job)
        path = race_path(year, rnd)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_bytes(data)
        temp.replace(path)
        job.update(state="ready", percent=100, message="Ready")
    except NoUsableData as exc:
        hint = "" if os.environ.get("F1_USERNAME") or year in MIRRORED else (
            " The F1 timing site needs an F1 TV subscription for this season. See the README for how to sign in.")
        job.update(state="error", message=f"This race cannot be replayed. {exc}{hint}")
    except Exception as exc:
        logging.exception("race %s-%s failed", year, rnd)
        job.update(state="error", message="The race data could not be loaded. The source may be down, or the race "
                   f"may be too recent (data appears 30 to 120 minutes after the finish). [{type(exc).__name__}]")


def start_job(year, rnd):
    if race_path(year, rnd).exists():
        return {"state": "ready", "percent": 100, "message": "Ready"}
    with jobs_lock:
        job = jobs.get((year, rnd))
        if job is None or job["state"] != "loading":
            job = jobs[(year, rnd)] = {"state": "loading", "percent": 1, "message": "Starting"}
            threading.Thread(target=run_job, args=(year, rnd, job), daemon=True).start()
    return dict(job)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, body, kind="application/json", code=200, **headers):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(body)

    def race_id(self, suffix):
        m = re.fullmatch(r"/api/races/(\d{1,4})/(\d{1,2})/" + suffix, self.path)
        if not m:
            return None
        year, rnd = int(m[1]), int(m[2])
        valid = (DEMO and year == 0 and rnd in (1, 2)) or FIRST_SEASON <= year <= dt.date.today().year
        return (year, rnd) if valid else None

    def do_GET(self):
        if self.path in STATIC:
            name, kind = STATIC[self.path]
            return self.reply((HERE / "static" / name).read_bytes(), kind + "; charset=utf-8")
        if self.path == "/api/seasons":
            years = list(range(dt.date.today().year, FIRST_SEASON - 1, -1))
            return self.reply([0] + years if DEMO else years)
        m = re.fullmatch(r"/api/seasons/(\d{1,4})", self.path)
        if m and ((DEMO and m[1] == "0") or FIRST_SEASON <= int(m[1]) <= dt.date.today().year):
            return self.reply(list_races(int(m[1])))
        race = self.race_id("status")
        if race:
            if race_path(*race).exists():
                return self.reply({"state": "ready", "percent": 100, "message": "Ready"})
            return self.reply(dict(jobs.get(race, {"state": "none", "percent": 0, "message": ""})))
        race = self.race_id("file")
        if race and race_path(*race).exists():
            return self.reply(race_path(*race).read_bytes(), "application/octet-stream", Content_Encoding="gzip")
        self.reply({"error": "not found"}, code=404)

    def do_POST(self):
        race = self.race_id("load")
        self.reply(start_job(*race) if race else {"error": "not found"}, code=200 if race else 404)


def main():
    global DEMO
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8018)
    parser.add_argument("--demo", action="store_true", help="add two made-up races that need no download")
    args = parser.parse_args()
    DEMO = args.demo
    logging.basicConfig(level=logging.WARNING)
    if not os.environ.get("F1_USERNAME"):
        # Otherwise FastF1 stops to ask for a login in the terminal, and the page hangs.
        sys.stdin = open(os.devnull)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Race replay: http://127.0.0.1:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
