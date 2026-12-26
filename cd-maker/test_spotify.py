"""Runs the Spotify client against a local stand-in for Spotify's servers."""
import base64
import hashlib
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, parse_qsl, urlsplit

import cd_maker
import spotify as sp

CLIENT = "a" * 32


class FakeSpotify(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, code, data, **headers):
        body = json.dumps(data).encode()
        self.send_response(code)
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        form = dict(parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
        fake = self.server
        if form["grant_type"] == "authorization_code":
            digest = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest())
            ok = form["code"] == "good" and digest.rstrip(b"=").decode() == fake.challenge
        else:
            ok = form["refresh_token"] == fake.refresh
        if not ok:
            return self.send(400, {"error": "invalid_grant"})
        fake.issued += 1
        fake.refresh = f"refresh{fake.issued}"
        self.send(200, {"access_token": f"access{fake.issued}", "expires_in": 3600, "refresh_token": fake.refresh})

    def do_GET(self):
        fake, url = self.server, urlsplit(self.path)
        if url.path == "/authorize":  # used when trying the page in a browser
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            fake.challenge = query["code_challenge"]
            self.send_response(302)
            self.send_header("Location", f"{query['redirect_uri']}?code=good&state={query['state']}")
            self.end_headers()
            return
        if self.headers["Authorization"] != f"Bearer access{fake.issued}":
            return self.send(401, {})
        if fake.busy:
            fake.busy -= 1
            return self.send(429, {}, Retry_After="0")
        if url.path == "/me":
            return self.send(200, {"id": "me"})
        if url.path not in fake.lists:
            return self.send(403, {})
        query = parse_qs(url.query)
        start, size, full = int(query["offset"][0]), int(query["limit"][0]), fake.lists[url.path]
        self.send(200, {"items": full[start:start + size], "total": len(full),
                        "next": "more" if start + size < len(full) else None})


def track(name, artist="Artist", ms=200000, kind="track"):
    return {"type": kind, "name": name, "artists": [{"name": artist}, {"name": "Guest"}],
            "album": {"name": "Album"}, "duration_ms": ms}


def start_fake():
    fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeSpotify)
    fake.issued, fake.refresh, fake.challenge, fake.busy = 0, "", "", 0
    fake.lists = {
        "/me/playlists": [
            {"id": "mine", "name": "Mine", "owner": {"id": "me"}, "items": {"total": 122}},
            {"id": "old", "name": "Old shape", "owner": {"id": "me"}, "tracks": {"total": 1}},
            {"id": "theirs", "name": "Theirs", "owner": {"id": "x"}}],
        "/playlists/mine/items": [{"item": track(f"Song {i}")} for i in range(120)] +
                                 [{"item": None}, {"item": track("Podcast", kind="episode")}],
        "/playlists/old/items": [{"track": track("Old")}],
        "/me/tracks": [{"track": track("Liked")}]}
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    return fake


class SpotifyTest(unittest.TestCase):
    def setUp(self):
        self.fake = start_fake()
        self.addCleanup(self.fake.server_close)
        self.addCleanup(self.fake.shutdown)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = f"http://127.0.0.1:{self.fake.server_address[1]}"
        self.settings = Path(temp.name) / "sub" / "spotify.json"
        for name, value in (("ACCOUNTS", base), ("API", base), ("SETTINGS", self.settings)):
            patch = mock.patch.object(sp, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.client = sp.Spotify("http://127.0.0.1:8765/callback")

    def login(self, code="good"):
        query = dict(parse_qsl(urlsplit(self.client.login_url(CLIENT)).query))
        self.fake.challenge = query["code_challenge"]
        self.client.finish_login(f"code={code}&state={query['state']}")

    def test_login_is_remembered_and_can_be_removed(self):
        self.login()
        self.assertEqual(self.client.status()["error"], "")
        self.assertEqual(self.settings.stat().st_mode & 0o777, 0o600)
        again = sp.Spotify("x")
        self.assertTrue(again.status()["connected"])
        self.assertEqual(len(again.playlists()), 4)
        self.assertIn(self.fake.refresh, self.settings.read_text())  # the replacement was saved
        again.disconnect()
        self.assertNotIn("refresh2", self.settings.read_text())
        self.assertFalse(sp.Spotify("x").status()["connected"])

    def test_bad_logins(self):
        with self.assertRaises(sp.SpotifyError):
            self.client.login_url("nope")
        self.client.login_url(CLIENT)
        self.client.finish_login("code=good&state=forged")
        self.assertIn("expired", self.client.error)
        self.login("bad")
        self.assertIn("didn't accept", self.client.error)
        self.assertFalse(self.client.status()["connected"])

    def test_playlists(self):
        self.login()
        found = {p["id"]: p for p in self.client.playlists()}
        self.assertEqual((found["mine"]["count"], found["old"]["count"]), (122, 1))
        self.assertTrue(found["mine"]["readable"])
        self.assertFalse(found["theirs"]["readable"])

    def test_tracks(self):
        self.login()
        found = self.client.tracks("mine")
        self.assertEqual([t["title"] for t in found], [f"Song {i}" for i in range(120)])
        self.assertEqual((found[0]["artist"], found[0]["seconds"]), ("Artist", 200))
        self.assertEqual(self.client.tracks("old")[0]["title"], "Old")
        self.assertEqual(self.client.tracks("liked")[0]["title"], "Liked")
        with self.assertRaisesRegex(sp.SpotifyError, "own or collaborate"):
            self.client.tracks("theirs")
        with self.assertRaises(sp.SpotifyError):
            self.client.tracks("../me")

    def test_recovers_from_expiry_and_rate_limit(self):
        self.login()
        self.client.access, self.fake.busy = "stale", 1
        self.assertEqual(len(self.client.tracks("liked")), 1)

    def test_fill_uses_own_files(self):
        self.login()
        library = cd_maker.Library()
        library.tracks = [{"path": "/x.mp3", "title": "Song 7", "artist": "Artist", "genre": "", "seconds": 201}]
        with mock.patch.object(cd_maker, "spotify", self.client):
            self.assertEqual(len(cd_maker.from_spotify("mine", False, True, library)), 120)
            owned = cd_maker.from_spotify("mine", True, False, library)
        self.assertEqual([(t["title"], t["path"], t["seconds"]) for t in owned], [("Song 7", "/x.mp3", 201)])


if __name__ == "__main__":
    unittest.main()
