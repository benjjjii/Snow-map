"""Runs the free music search against a local stand-in for the Internet Archive."""
import json
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, unquote, urlsplit

import cd_maker
import free_music as fm

CC = "http://creativecommons.org/licenses/by-nc/3.0/"


class FakeArchive(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        url, fake = urlsplit(self.path), self.server
        parts = unquote(url.path).strip("/").split("/", 2)
        code, body = 200, b""
        if parts[0] == "advancedsearch.php":
            fake.query = parse_qs(url.query)["q"][0]
            body = json.dumps({"response": {"docs": [
                {"identifier": k, "licenseurl": v["metadata"].get("licenseurl")}
                for k, v in fake.releases.items()] if "nothing" not in fake.query else []}}).encode()
        elif parts[0] == "metadata":
            body = json.dumps(fake.releases[parts[1]]).encode()
        elif parts[0] == "download" and "missing" not in parts[2]:
            body = fake.mp3 if "broken" not in parts[2] else b"not music"
        else:
            code = 404
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def start_fake():
    fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeArchive)
    fake.mp3 = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=440:duration=60", "-f", "mp3", "-"],
                              capture_output=True, check=True).stdout
    fake.query = ""
    fake.releases = {
        "open-1": {"metadata": {"licenseurl": CC, "creator": ["Band", "Other"]}, "files": [
            {"name": "01 One & Two.mp3", "title": "One & Two", "length": "60.0", "size": "900"},
            {"name": "01 One & Two_64kb.mp3", "title": "One & Two", "length": "1:00", "size": "400"},
            {"name": "02_No_Title.mp3", "length": "1:00", "size": "900"},
            {"name": "long.mp3", "length": "1:10:00"}, {"name": "hidden.mp3", "length": "60", "private": "true"},
            {"name": "cover.jpg"}]},
        "open-2": {"metadata": {"licenseurl": CC, "creator": "Duo"}, "files": [
            {"name": "missing.mp3", "title": "Missing", "length": "60"},
            {"name": "broken.mp3", "title": "Broken", "length": "60"}]},
        "closed": {"metadata": {"creator": "Label"}, "files": [{"name": "a.mp3", "title": "Closed", "length": "60"}]},
        "fake-cc": {"metadata": {"licenseurl": "http://example.com/?creativecommons.org/licenses/", "creator": "X"},
                    "files": [{"name": "a.mp3", "title": "Fake", "length": "60"}]}}
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    return fake


class FreeMusicTest(unittest.TestCase):
    def setUp(self):
        self.fake = start_fake()
        self.addCleanup(self.fake.server_close)
        self.addCleanup(self.fake.shutdown)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "free"
        for name, value in (("ARCHIVE", f"http://127.0.0.1:{self.fake.server_address[1]}"), ("FOLDER", self.folder)):
            patch = mock.patch.object(fm, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_search_offers_only_open_licences(self):
        found = {t["title"]: t for t in fm.search('Hip-Hop" OR x')}
        self.assertEqual(set(found), {"One & Two", "No Title", "Missing", "Broken"})
        self.assertEqual(found["One & Two"]["free"]["file"], "01 One & Two.mp3")
        self.assertEqual((found["No Title"]["artist"], found["No Title"]["seconds"]), ("Band", 60))
        self.assertIn('subject:"hip hop or x"', self.fake.query)
        with self.assertRaisesRegex(fm.FreeMusicError, "No free music"):
            fm.search("nothing")

    def test_download(self):
        wanted = fm.search("rock") + [{"title": "Closed", "free": {"id": "closed", "file": "a.mp3"}},
                                      {"title": "Bad", "free": {"id": "../x", "file": "a.mp3"}}]
        library = cd_maker.Library()
        result = cd_maker.download_free(wanted, library, lambda *a: None)
        self.assertEqual((len(result["files"]), len(result["problems"])), (2, 4))
        self.assertEqual({t["title"] for t in library.tracks}, {"One & Two", "No Title"})
        tagged = cd_maker.probe(library.match("Band", "No Title")["path"])
        self.assertEqual((tagged["title"], tagged["artist"]), ("No Title", "Band"))
        files = sorted(p.name for p in self.folder.rglob("*") if p.is_file())
        self.assertEqual(files, ["01_One_Two.mp3", "02_No_Title.mp3", "sources.txt"])
        cd_maker.download_free(wanted, library, lambda *a: None)
        self.assertEqual(len(library.tracks), 2)
        self.assertEqual((self.folder / "sources.txt").read_text().count("No Title"), 1)


if __name__ == "__main__":
    unittest.main()
