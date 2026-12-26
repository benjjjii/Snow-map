"""Find and download openly licensed music from the Internet Archive's Netlabels collection.

Only releases that carry a Creative Commons licence or public domain mark are offered.
"""
import json
import os
import random
import re
import subprocess
import tempfile
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ARCHIVE = "https://archive.org"
FOLDER = Path.home() / "Music" / "CD Maker Free Music"
RELEASES = 30  # releases opened per search
SHORTEST, LONGEST = 45, 12 * 60  # leaves out jingles and hour-long DJ mixes
BIGGEST_FILE = 200_000_000
OPEN_LICENCE = re.compile(r"https?://(www\.)?creativecommons\.org/(licenses|publicdomain)/", re.I)


class FreeMusicError(Exception):
    """A problem to show to the user as it is."""


def fetch(path, query=None):
    url = ARCHIVE + path + ("?" + urllib.parse.urlencode(query, doseq=True) if query else "")
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "cd-maker"}), timeout=30)


def first(value):
    """Archive fields can be a string, a list or missing."""
    value = value[0] if isinstance(value, list) and value else value
    return value.strip() if isinstance(value, str) else ""


def seconds(length):
    """Lengths come as '245.3', '4:05' or '1:02:03'."""
    try:
        total = 0.0
        for part in str(length).split(":"):
            total = total * 60 + float(part)
        return total
    except ValueError:
        return 0.0


def release_tracks(identifier):
    """The MP3s in one release, or nothing if it isn't openly licensed."""
    if not re.fullmatch(r"[A-Za-z0-9][\w.-]*", identifier, re.A):
        return []
    with fetch(f"/metadata/{identifier}") as response:
        data = json.load(response)
    about = data.get("metadata") or {}
    licence = first(about.get("licenseurl"))
    if not OPEN_LICENCE.match(licence):
        return []
    best = {}
    for file in data.get("files") or []:
        name, length = file.get("name", ""), seconds(file.get("length", ""))
        if not name.lower().endswith(".mp3") or file.get("private") == "true" \
                or not SHORTEST <= length <= LONGEST:
            continue
        stem = re.sub(r"_(64kb|vbr)$", "", Path(name).stem)
        title = first(file.get("title")) or re.sub(r"^\d{1,3}[\s._-]+", "", stem).replace("_", " ")
        size = int(file["size"]) if str(file.get("size", "")).isdigit() else 0
        # A release can hold the same song at several qualities. Keep the biggest.
        if stem not in best or size > best[stem][0]:
            best[stem] = size, {
                "title": title, "seconds": length, "estimated": False, "path": None,
                "artist": first(file.get("artist")) or first(file.get("creator")) or first(about.get("creator")),
                "free": {"id": identifier, "file": name, "licence": licence,
                         "page": f"https://archive.org/details/{identifier}"}}
    return [track for _, track in best.values()]


def search(text):
    words = " ".join(re.findall(r"\w+", text.lower()))
    if not words:
        raise FreeMusicError("Type a genre or artist first.")
    try:
        with fetch("/advancedsearch.php", {
                "q": f'collection:netlabels AND mediatype:audio AND (subject:"{words}" OR creator:"{words}")',
                "fl[]": ["identifier", "licenseurl"], "sort[]": "downloads desc",
                "rows": 150, "page": 1, "output": "json"}) as response:
            found = json.load(response)["response"]["docs"]
    except (OSError, ValueError, KeyError) as error:
        raise FreeMusicError(f"Couldn't search the Internet Archive. Try again in a minute. ({error})") from error
    releases = [r["identifier"] for r in found if OPEN_LICENCE.match(first(r.get("licenseurl")))]

    def open_release(identifier):
        try:
            return release_tracks(identifier)
        except (OSError, ValueError):
            return None  # one bad release shouldn't spoil the search

    # A random handful of the popular ones, so searching again gives different music.
    with ThreadPoolExecutor(6) as pool:
        opened = list(pool.map(open_release, random.sample(releases, min(RELEASES, len(releases)))))
    if opened and all(tracks is None for tracks in opened):
        raise FreeMusicError("The Internet Archive isn't responding. Try again in a minute.")
    tracks = [track for tracks in opened for track in tracks or []]
    if not tracks:
        raise FreeMusicError(f"No free music found for “{text.strip()}”. Try a broad genre such as "
                             "ambient, electronic, jazz or rock. Well-known artists are rarely here.")
    random.shuffle(tracks)
    return tracks


def safe(text):
    return re.sub(r"[^\w.-]+", "_", text).strip("._")[-100:] or "track"


def download(identifier, name):
    """Save one track, tagged, and return its path. Skips tracks already saved."""
    track = next((t for t in release_tracks(identifier) if t["free"]["file"] == name), None)
    if not track:
        raise FreeMusicError("That track is no longer offered under an open licence.")
    target = FOLDER / safe(identifier) / (safe(name[:-4]) + ".mp3")
    if target.exists():
        return target, track
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".") as work:
        raw, tagged = Path(work, "raw"), Path(work, "tagged")
        size = 0
        with fetch(f"/download/{identifier}/{urllib.parse.quote(name)}") as response, open(raw, "wb") as file:
            expected = response.headers.get("Content-Length")
            while block := response.read(1 << 18):
                size += len(block)
                if size > BIGGEST_FILE:
                    raise FreeMusicError("The file is unexpectedly large.")
                file.write(block)
        if expected and size != int(expected):
            raise FreeMusicError("The download was cut short.")
        # Copy the audio untouched, and fill in the tags that many releases lack.
        result = subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-f", "mp3", "-i", f"file:{raw}", "-map", "0:a:0", "-c", "copy",
             "-metadata", f"title={track['title']}", "-metadata", f"artist={track['artist']}",
             "-f", "mp3", f"file:{tagged}"], capture_output=True)
        if result.returncode:
            raise FreeMusicError("The file isn't a working MP3.")
        os.replace(tagged, target)
    with open(FOLDER / "sources.txt", "a", encoding="utf-8") as log:
        log.write(f"{track['artist']} - {track['title']}\n  {track['free']['page']}\n  {track['free']['licence']}\n")
    return target, track
