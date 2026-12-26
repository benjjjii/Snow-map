#!/usr/bin/env python3
"""CD Maker: plan a playlist, fit it to an audio CD, and build a burnable WAV + CUE image.

Needs Python 3.10+ and ffmpeg. Run it, then use the page that opens in your browser.
"""
import csv
import difflib
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import threading
import unicodedata
import urllib.parse
import urllib.request
import wave
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import free_music
from spotify import Spotify, SpotifyError

HERE = Path(__file__).resolve().parent
CACHE = Path.home() / ".cache" / "cd-maker" / "library.json"
OUTPUT = Path.home() / "CD Images"

# Red Book audio: 75 sectors a second, 2352 bytes (588 stereo 16-bit samples) each.
SECTORS_PER_SECOND = 75
SECTOR_BYTES = 2352
MIN_TRACK_SECTORS = 4 * SECTORS_PER_SECOND
MAX_TRACKS = 99
# Ten seconds below nominal, because blanks vary slightly in real capacity.
CAPACITY = {
    "80": (80 * 60 - 10) * SECTORS_PER_SECOND,
    "74": (74 * 60 - 10) * SECTORS_PER_SECOND,
}
GUESS_SECONDS = 240  # used when a track's length can't be found
TARGET_LUFS = -16.0
PEAK_CEILING_DB = -1.0

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".aac", ".flac", ".wav", ".aif", ".aiff",
                    ".ogg", ".oga", ".opus", ".wma", ".alac"}


class UserError(Exception):
    """A problem to show to the user as it is."""


# ---------- matching song names ----------

VERSION_WORDS = {"live", "remix", "mix", "acoustic", "demo", "instrumental", "karaoke", "cover"}
NOISE = re.compile(
    r"remaster|\bfeat\b|\bft\b|\bfeaturing\b|single version|album version|"
    r"original mix|\bmono\b|\bstereo\b|\bexplicit\b", re.I)


def plain(text):
    text = unicodedata.normalize("NFKD", (text or "").casefold())
    text = "".join(c for c in text if not unicodedata.combining(c)).replace("&", " and ")
    return " ".join(re.sub(r"['’`]", "", text).translate(_PUNCTUATION).split())


class _Punctuation(dict):
    def __missing__(self, code):
        return code if chr(code).isalnum() else " "


_PUNCTUATION = _Punctuation()


def title_key(title):
    """Drop '(Remastered 2009)', 'feat. X' and so on, but keep 'Live', 'Remix' etc."""
    title = re.sub(r"[(\[]([^)\]]*)[)\]]",
                   lambda m: " " if NOISE.search(m[1]) else f" {m[1]} ", title or "")
    head, *rest = re.split(r"\s+[-–—]\s+", title)
    title = " ".join([head] + [part for part in rest if not NOISE.search(part)])
    title = re.sub(r"\s(feat\.?|ft\.?|featuring)\s.*", "", title, flags=re.I)
    return plain(title)


def titles_match(a, b):
    a, b = title_key(a), title_key(b)
    if not a or not b:
        return False
    if a == b:
        return True
    wa, wb = set(a.split()), set(b.split())
    if wa & VERSION_WORDS != wb & VERSION_WORDS:
        return False
    if re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.9


def artists_match(a, b):
    a, b = re.sub(r"^the ", "", plain(a)), re.sub(r"^the ", "", plain(b))
    if not a or not b:
        return False
    return f" {a} " in f" {b} " or f" {b} " in f" {a} " or \
        difflib.SequenceMatcher(None, a, b).ratio() >= 0.88


# ---------- your music folder ----------

def probe(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
         "format=duration:format_tags:stream=duration:stream_tags", "-of", "json", f"file:{path}"],
        capture_output=True, timeout=60)
    info = json.loads(result.stdout or b"{}")
    if not info.get("streams"):
        return None
    stream, fmt = info["streams"][0], info.get("format", {})
    seconds = float(fmt.get("duration") or stream.get("duration") or 0)
    if seconds <= 0:
        return None
    tags = {k.lower(): v for k, v in {**stream.get("tags", {}), **fmt.get("tags", {})}.items()}
    title, artist = tags.get("title", ""), tags.get("artist") or tags.get("album_artist", "")
    if not title:
        # Fall back on names such as "03 - Artist - Title.mp3" or "03 Title.mp3".
        name = re.sub(r"^\d{1,3}(\s*[-._]\s*|\s+)", "", Path(path).stem)
        parts = re.split(r"\s+[-–—]\s+", name, maxsplit=1)
        title = parts[-1]
        artist = artist or (parts[0] if len(parts) == 2 else "")
    return {"path": str(path), "title": title, "artist": artist,
            "genre": tags.get("genre", ""), "seconds": seconds}


class Library:
    def __init__(self):
        self.tracks, self.unreadable = [], 0

    def scan(self, folders, progress=lambda done, total: None):
        files = set()
        for folder in folders:
            root = Path(folder).expanduser()
            if not root.is_dir():
                raise UserError(f"Folder not found: {folder}")
            for base, _, names in os.walk(root.resolve()):
                files.update(Path(base, n) for n in names
                             if Path(n).suffix.lower() in AUDIO_EXTENSIONS and not n.startswith("._"))
        try:
            cache = json.loads(CACHE.read_text("utf-8"))
        except (OSError, ValueError):
            cache = {}

        def read(path):
            try:
                stat = path.stat()
                key = f"{stat.st_size}:{stat.st_mtime_ns}"
                old = cache.get(str(path))
                if old and old["key"] == key:
                    return path, old
                return path, {"key": key, "track": probe(path)}
            except (OSError, ValueError, subprocess.TimeoutExpired):
                return path, None

        tracks, bad = [], 0
        with ThreadPoolExecutor(8) as pool:
            for done, (path, entry) in enumerate(pool.map(read, sorted(files)), 1):
                if entry:
                    cache[str(path)] = entry
                if entry and entry["track"]:
                    tracks.append(entry["track"])
                else:
                    bad += 1
                progress(done, len(files))
        self.tracks, self.unreadable = tracks, bad
        try:
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            CACHE.write_text(json.dumps(cache), "utf-8")
        except OSError:
            pass  # only makes the next scan slower

    def match(self, artist, title):
        for track in self.tracks:
            if titles_match(track["title"], title) and (not artist or artists_match(track["artist"], artist)):
                return track
        return None

    def link(self, wanted):
        """Attach the user's own file to a wanted track, if they have it."""
        found = self.match(wanted.get("artist", ""), wanted.get("title", ""))
        return {**wanted, "artist": wanted.get("artist") or found["artist"], "path": found["path"],
                "seconds": found["seconds"], "estimated": False} if found else {**wanted, "path": None}


# ---------- Apple's public song catalogue (names, lengths and shop links only) ----------

def catalogue(term, country="US", attribute=None, limit=200):
    query = {"term": term, "media": "music", "entity": "song", "limit": limit, "country": country}
    if attribute:
        query["attribute"] = attribute
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode(query)
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            results = json.load(response).get("results", [])
    except (OSError, ValueError) as error:
        raise UserError("Couldn't reach Apple's song catalogue. Check your connection, or wait a "
                        f"minute if you've searched a lot. ({error})") from error
    return [{"artist": r["artistName"], "title": r["trackName"], "seconds": r["trackTimeMillis"] / 1000,
             "genre": r.get("primaryGenreName", ""), "url": r.get("trackViewUrl", ""),
             "path": None, "estimated": False}
            for r in results if r.get("trackTimeMillis") and r.get("trackName") and r.get("artistName")]


def suggest(kind, query, source, country, library):
    query = query.strip()
    if not plain(query):
        raise UserError("Type an artist or genre first.")
    if source == "library":
        if kind == "artist":
            found = [t for t in library.tracks if artists_match(t["artist"], query)]
        else:
            found = [t for t in library.tracks if plain(query) in plain(t["genre"])]
        found = random.sample(found, len(found))
    elif kind == "artist":
        found = [t for t in catalogue(query, country, "artistTerm") if artists_match(t["artist"], query)]
    else:
        def in_genre():
            return [t for t in found if plain(query) in plain(t["genre"])]
        found = catalogue(query, country, "genreIndex")
        if len(in_genre()) < 25:
            found += catalogue(query, country)
        found = in_genre()
    unique = {}
    for track in found:
        if source != "library" and set(title_key(track["title"]).split()) & VERSION_WORDS:
            continue
        unique.setdefault((title_key(track["title"]), plain(track["artist"])), track)
    if not unique:
        where = "your music folder" if source == "library" else "the catalogue"
        raise UserError(f"Nothing found for “{query}” in {where}.")
    tracks = list(unique.values())
    return tracks if source == "library" else [library.link(t) for t in tracks]


def parse_list(text):
    """Read 'Artist - Title' lines, or a CSV exported from a streaming playlist."""
    text = text.lstrip("\ufeff").strip()
    rows = list(csv.reader(io.StringIO(text)))
    header = [plain(cell) for cell in rows[0]] if rows else []

    def column(*names):
        return next((header.index(n) for n in names if n in header), None)

    title_at = column("track name", "title", "track", "song", "name")
    artist_at = column("artist name s", "artist name", "artist names", "artist", "artists")
    if title_at is not None and artist_at is not None:
        length_at = column("duration ms", "track duration ms")
        wanted = []
        for row in rows[1:]:
            cell = lambda i: row[i].strip() if i is not None and i < len(row) else ""
            if cell(title_at):
                item = {"title": cell(title_at), "artist": re.split(r"[;,]", cell(artist_at))[0].strip()}
                if cell(length_at).isdigit():
                    item["seconds"] = int(cell(length_at)) / 1000
                wanted.append(item)
        return wanted
    wanted = []
    for line in text.splitlines():
        line = re.sub(r"^\s*\d{1,2}[.)]\s+", "", line).strip()
        if not line:
            continue
        parts = re.split(r"\s+[-–—]\s+", line, maxsplit=1)
        if len(parts) == 2:
            wanted.append({"artist": parts[0], "title": parts[1]})
        else:
            title, by, artist = line.rpartition(" by ")
            wanted.append({"artist": artist, "title": title} if by else {"artist": "", "title": line})
    return wanted


def look_up_list(text, country, library):
    tracks, lookups = [], 15  # Apple allows roughly 20 searches a minute
    for item in parse_list(text):
        track = library.link(item)
        if not track["path"] and "seconds" not in track:
            track.update(seconds=GUESS_SECONDS, estimated=True)
            if lookups:
                lookups -= 1
                try:
                    options = catalogue(f"{track['artist']} {track['title']}".strip(), country, limit=10)
                except UserError:
                    options, lookups = [], 0
                for option in options:
                    if titles_match(option["title"], track["title"]) and (
                            not track["artist"] or artists_match(option["artist"], track["artist"])):
                        track = option
                        break
        tracks.append(track)
    if not tracks:
        raise UserError("No tracks found in that list. Use one “Artist - Title” per line.")
    return tracks


def from_spotify(playlist_id, owned_only, shuffle, library):
    tracks = []
    for item in spotify.tracks(playlist_id):
        track = library.link({"artist": item["artist"], "title": item["title"],
                              "seconds": item["seconds"] or GUESS_SECONDS, "estimated": not item["seconds"]})
        if track["path"] or not owned_only:
            tracks.append(track)
    if not tracks:
        raise UserError("You don't have files for any songs in that playlist yet." if owned_only
                        else "There are no songs in that playlist.")
    return random.sample(tracks, len(tracks)) if shuffle else tracks


def download_free(wanted, library, progress):
    """Download the free tracks on the CD. One failure doesn't stop the rest."""
    files, problems = [], []
    for number, item in enumerate(wanted):
        progress(f"Downloading {number + 1} of {len(wanted)}: {item.get('title', '')}", number / len(wanted))
        free = item["free"]
        try:
            path, about = free_music.download(str(free["id"]), str(free["file"]))
            track = probe(path)
            if not track:
                raise UserError("The file has no playable audio.")
        except (UserError, free_music.FreeMusicError, OSError, ValueError) as error:
            problems.append(f"{item.get('title', '')}: {error}")
            continue
        track.update(title=about["title"], artist=about["artist"])
        library.tracks = [t for t in library.tracks if t["path"] != track["path"]] + [track]
        files.append({"id": free["id"], "file": free["file"], "path": track["path"], "seconds": track["seconds"]})
    return {"files": files, "problems": problems}


# ---------- fitting the disc ----------

def track_sectors(seconds):
    return max(MIN_TRACK_SECTORS, math.ceil(round(seconds * SECTORS_PER_SECOND, 3)))


def disc_sectors(tracks, gap_seconds):
    gaps = max(0, len(tracks) - 1) * gap_seconds * SECTORS_PER_SECOND
    return sum(track_sectors(t["seconds"]) for t in tracks) + gaps


def fit(candidates, already, disc, gap_seconds, per_artist=0):
    """Take candidates in order, skipping any that don't fit."""
    chosen, counts = [], {}
    have = {(title_key(t["title"]), plain(t["artist"])) for t in already}
    for track in candidates:
        artist = plain(track["artist"])
        if (title_key(track["title"]), artist) in have or (per_artist and counts.get(artist, 0) >= per_artist):
            continue
        trial = already + chosen + [track]
        if len(trial) <= MAX_TRACKS and disc_sectors(trial, gap_seconds) <= CAPACITY[disc]:
            chosen.append(track)
            counts[artist] = counts.get(artist, 0) + 1
    return chosen


# ---------- building the image ----------

def loudness_gain(path):
    """dB change that levels the track without letting its peaks clip."""
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-i", f"file:{path}", "-map", "0:a:0",
         "-af", "loudnorm=print_format=json", "-f", "null", "-"], capture_output=True)
    found = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", result.stderr.decode("utf-8", "replace"))
    if not found:
        return 0.0
    data = json.loads(found[-1])
    loudness, peak = float(data["input_i"]), float(data["input_tp"])
    if not math.isfinite(loudness) or not math.isfinite(peak):
        return 0.0  # silence
    return min(TARGET_LUFS - loudness, PEAK_CEILING_DB - peak)


def decode(track, gain, sinks):
    """Write a track as CD audio to every sink, padded to whole sectors. Returns the sector count."""
    label = f"{track['artist']} - {track['title']}"
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-nostdin", "-i", f"file:{track['path']}", "-map", "0:a:0", "-af",
             f"volume={gain:.2f}dB:precision=double,aresample=44100:osf=s16:dither_method=triangular",
             "-ac", "2", "-f", "s16le", "-"], stdout=subprocess.PIPE, stderr=errors)
        size = 0
        try:
            while block := process.stdout.read(1 << 20):
                size += len(block)
                for sink in sinks:
                    sink.writeframesraw(block)
        finally:
            process.stdout.close()
            if process.poll() is None and size == 0:
                process.kill()
            code = process.wait()
        errors.seek(0)
        detail = errors.read(300).decode("utf-8", "replace").strip()
    seconds = size / (SECTOR_BYTES * SECTORS_PER_SECOND)
    if code or not size or seconds < track["seconds"] * 0.95 - 1:
        raise UserError(f"Couldn't read all of “{label}”. The file may be damaged or copy-protected. {detail}")
    sectors = max(MIN_TRACK_SECTORS, math.ceil(size / SECTOR_BYTES))
    for sink in sinks:
        sink.writeframesraw(bytes(sectors * SECTOR_BYTES - size))
    return sectors


def msf(sectors):
    return f"{sectors // 4500:02d}:{sectors // 75 % 60:02d}:{sectors % 75:02d}"


def cd_text(text, fallback):
    """CD-TEXT is reliable only in plain ASCII."""
    text = unicodedata.normalize("NFKD", text.translate({0x2019: "'", 0x2018: "'", 0x2013: "-", 0x2014: "-"}))
    text = " ".join(text.encode("ascii", "ignore").decode().replace('"', "'").split())
    return text[:80] if re.search(r"\w", text) else fallback


def safe_name(text, fallback):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text).strip(" .")[:80].strip(" .") or fallback


def open_wav(path):
    wav = wave.open(str(path), "wb")
    wav.setnchannels(2)
    wav.setsampwidth(2)
    wav.setframerate(44100)
    return wav


def build(tracks, name, disc, gap_seconds, level, separate, output=OUTPUT, progress=lambda text, part: None):
    if not tracks:
        raise UserError("Add some tracks first.")
    if len(tracks) > MAX_TRACKS:
        raise UserError(f"An audio CD holds at most {MAX_TRACKS} tracks.")
    needed = disc_sectors(tracks, gap_seconds)
    if needed > CAPACITY[disc]:
        raise UserError(f"This is {msf(needed - CAPACITY[disc])[:5]} too long for the disc. Remove a track or two.")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(output).free < needed * SECTOR_BYTES * (2 if separate else 1) + 50_000_000:
        raise UserError(f"Not enough free disk space in {output}.")

    base = safe_name(name, "My CD")
    work = Path(tempfile.mkdtemp(prefix=".building-", dir=output))
    try:
        cue = [f'PERFORMER "Various Artists"', f'TITLE "{cd_text(name, "My CD")}"',
               f'FILE "{cd_text(base, "My CD")}.wav" WAVE']
        listing, position, gap = [name, ""], 0, gap_seconds * SECTORS_PER_SECOND
        if len({plain(t["artist"]) for t in tracks}) == 1:
            cue[0] = f'PERFORMER "{cd_text(tracks[0]["artist"], "Unknown")}"'
        if separate:
            (work / "tracks").mkdir()
        with open_wav(work / f"{cd_text(base, 'My CD')}.wav") as image:
            for number, track in enumerate(tracks, 1):
                label = f"{track['artist'] or 'Unknown'} - {track['title']}"
                progress(f"Track {number} of {len(tracks)}: {label}", (number - 1) / len(tracks))
                gain = loudness_gain(track["path"]) if level else 0.0
                cue += [f"  TRACK {number:02d} AUDIO",
                        f'    TITLE "{cd_text(track["title"], f"Track {number}")}"',
                        f'    PERFORMER "{cd_text(track["artist"], "Unknown")}"']
                if gap and number > 1:
                    cue.append(f"    INDEX 00 {msf(position)}")
                    image.writeframesraw(bytes(gap * SECTOR_BYTES))
                    position += gap
                cue.append(f"    INDEX 01 {msf(position)}")
                sinks = [image]
                if separate:
                    sinks.append(open_wav(work / "tracks" / f"{number:02d} - {safe_name(label, 'Track')}.wav"))
                try:
                    length = decode(track, gain, sinks)
                finally:
                    for sink in sinks[1:]:
                        sink.close()
                position += length
                if position > CAPACITY[disc]:
                    raise UserError("The decoded audio is longer than the files claimed and no longer fits. "
                                    "Remove a track and try again.")
                listing.append(f"{number:2d}. {label}  ({msf(length)[:5]})")
        listing += ["", f"Total {msf(position)[:5]}"]
        (work / f"{cd_text(base, 'My CD')}.cue").write_text("\r\n".join(cue) + "\r\n", "ascii", newline="")
        (work / "track list.txt").write_text("\n".join(listing) + "\n", "utf-8")
        target, copy = output / base, 2
        while target.exists():
            target, copy = output / f"{base} ({copy})", copy + 1
        os.chmod(work, 0o755)
        work.rename(target)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    return {"folder": str(target), "sectors": position, "minutes": msf(position)[:5]}


# ---------- the local web page ----------

PORT = int(os.environ.get("CD_MAKER_PORT", 8765))
library = Library()
spotify = Spotify(f"http://127.0.0.1:{PORT}/callback")
job = {"running": False, "text": "", "part": 0, "error": "", "result": None}
job_lock = threading.Lock()


def start_job(work):
    with job_lock:
        if job["running"]:
            raise UserError("Something is already running. Wait for it to finish.")
        job.update(running=True, text="Starting…", part=0, error="", result=None)

    def run():
        try:
            job["result"] = work(lambda text, part: job.update(text=text, part=part))
        except UserError as error:
            job["error"] = str(error)
        except Exception as error:  # keep the page usable whatever happens
            job["error"] = f"Unexpected problem: {error!r}"
        job["running"] = False

    threading.Thread(target=run, daemon=True).start()
    return {}


def api(action, data):
    country = data.get("country", "US")
    country = country if re.fullmatch(r"[A-Z]{2}", country) else "US"
    disc = data.get("disc") if data.get("disc") in CAPACITY else "80"
    gap = 2 if data.get("gap") else 0
    tracks = data.get("tracks", [])
    if action == "status":
        return job
    if action == "scan":
        folders = [f.strip() for f in data.get("folders", "").splitlines() if f.strip()]
        if not folders:
            raise UserError("Enter your music folder first.")

        if free_music.FOLDER.is_dir():
            folders.append(str(free_music.FOLDER))

        def scan(progress):
            library.scan(folders, lambda done, total: progress(f"Reading {done} of {total} files", done / total))
            return {"count": len(library.tracks), "unreadable": library.unreadable}
        return start_job(scan)
    if action == "suggest":
        found = suggest(data["kind"], data["query"], data["source"], country, library)
        varied = 3 if data["kind"] == "genre" else 0
        return {"tracks": fit(found, tracks, disc, gap, varied)}
    if action == "list":
        return {"tracks": look_up_list(data["text"], country, library)}
    if action == "free_search":
        return {"tracks": fit(free_music.search(data.get("query", "")), tracks, disc, gap, per_artist=2)}
    if action == "free_download":
        wanted = [t for t in tracks if t.get("free") and not t.get("path")]
        if not wanted:
            raise UserError("There are no free songs waiting to download.")
        return start_job(lambda progress: download_free(wanted, library, progress))
    if action == "spotify_status":
        return spotify.status()
    if action == "spotify_login":
        return {"url": spotify.login_url(data.get("client_id", ""))}
    if action == "spotify_disconnect":
        spotify.disconnect()
        return {}
    if action == "spotify_playlists":
        return {"playlists": spotify.playlists()}
    if action == "spotify_export":
        return {"tracks": spotify.tracks(data.get("playlist", ""))}
    if action == "spotify_fill":
        found = from_spotify(data.get("playlist", ""), data.get("owned"), data.get("shuffle"), library)
        return {"tracks": fit(found, tracks, disc, gap), "available": len(found)}
    if action == "search":
        words = plain(data["query"]).split()
        return {"tracks": [t for t in library.tracks if words and all(
            w in plain(f"{t['artist']} {t['title']}") for w in words)][:30]}
    if action == "relink":
        return {"tracks": [t if t.get("path") else library.link(t) for t in tracks]}
    if action == "build":
        known = {t["path"]: t for t in library.tracks}
        if any(t.get("path") not in known for t in tracks):
            raise UserError("Some tracks have no audio file yet. Add the files and rescan, or remove those tracks.")
        full = [{**known[t["path"]], "title": t["title"], "artist": t["artist"]} for t in tracks]
        return start_job(lambda progress: build(full, data.get("name", "").strip() or "My CD", disc, gap,
                                                bool(data.get("level")), bool(data.get("separate")),
                                                progress=progress))
    raise UserError("Unknown action.")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body, kind):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        """Refuse requests that other websites try to send to this server."""
        port = self.server.server_address[1]
        if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return True
        self.reply(403, b"Forbidden", "text/plain")
        return False

    def do_GET(self):
        if not self.local():
            return
        path, _, query = self.path.partition("?")
        if path == "/callback" or self.headers["Host"].startswith("localhost"):
            if path == "/callback":
                spotify.finish_login(query)
            # One address only, so the page's saved playlist survives signing in.
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path != "/":
            return self.reply(404, b"Not found", "text/plain")
        page = (HERE / "page.html").read_text("utf-8")
        page = page.replace("__MUSIC__", json.dumps(str(Path.home() / "Music")).replace("<", "\\u003c"))
        page = page.replace("__CAPACITY__", json.dumps(CAPACITY))
        self.reply(200, page.encode(), "text/html; charset=utf-8")

    def do_POST(self):
        if not self.local():
            return
        # Requiring JSON makes browsers block cross-site posts.
        if self.headers.get("Content-Type") != "application/json":
            return self.reply(415, b"JSON only", "text/plain")
        code = 200
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            answer = api(self.path.removeprefix("/api/"), data)
        except (UserError, SpotifyError, free_music.FreeMusicError) as error:
            code, answer = 400, {"error": str(error)}
        except Exception as error:
            code, answer = 500, {"error": f"Unexpected problem: {error!r}"}
        self.reply(code, json.dumps(answer).encode(), "application/json")


def main():
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise SystemExit(f"{tool} is missing. Install ffmpeg first (see README.md).")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://127.0.0.1:{PORT}/"
    print(f"CD Maker is running at {url}\nPress Ctrl+C to stop.")
    if not os.environ.get("CD_MAKER_NO_BROWSER"):
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
