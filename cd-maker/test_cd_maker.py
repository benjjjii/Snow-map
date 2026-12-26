import re
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import cd_maker as cd


def song(title, seconds=240, artist="A"):
    return {"title": title, "artist": artist, "seconds": seconds}


class Matching(unittest.TestCase):
    def test_same_song(self):
        for a, b in [("Dreams - 2004 Remaster", "Dreams"), ("Halo (feat. X)", "Halo"),
                     ("Don’t Stop", "Dont Stop"), ("Déjà Vu", "Deja Vu"), ("Song ft. Someone", "Song")]:
            self.assertTrue(cd.titles_match(a, b), (a, b))

    def test_different_song(self):
        for a, b in [("Another Brick in the Wall, Pt. 1", "Another Brick in the Wall, Pt. 2"),
                     ("Another Brick in the Wall (Live)", "Another Brick in the Wall"),
                     ("Dreams (Remix)", "Dreams"), ("", "")]:
            self.assertFalse(cd.titles_match(a, b), (a, b))

    def test_artists(self):
        self.assertTrue(cd.artists_match("The Beatles", "beatles"))
        self.assertTrue(cd.artists_match("Queen & David Bowie", "Queen"))
        self.assertFalse(cd.artists_match("Queensryche", "Queen"))


class Lists(unittest.TestCase):
    def test_lines(self):
        self.assertEqual(cd.parse_list("1. Queen - Bohemian Rhapsody\n\nHalo by Beyoncé\n99 Luftballons"),
                         [{"artist": "Queen", "title": "Bohemian Rhapsody"},
                          {"artist": "Beyoncé", "title": "Halo"}, {"artist": "", "title": "99 Luftballons"}])

    def test_playlist_csv(self):
        text = '\ufeff"Track URI","Track Name","Artist Name(s)","Duration (ms)"\n"x","One, Two","Ann;Bob","61000"\n'
        self.assertEqual(cd.parse_list(text), [{"title": "One, Two", "artist": "Ann", "seconds": 61.0}])


class Suggesting(unittest.TestCase):
    def test_genre_filters_and_deduplicates(self):
        def results(*items):
            return [{**song(t, artist=a), "genre": g} for t, a, g in items]
        answers = [results(("One", "X", "Reggae"), ("One (Remastered)", "X", "Reggae"), ("No", "Y", "Pop")),
                   results(("Two", "Z", "Reggae"), ("Two (Live)", "Z", "Reggae"))]
        with mock.patch.object(cd, "catalogue", side_effect=answers):
            found = cd.suggest("genre", "reggae", "catalogue", "GB", cd.Library())
        self.assertEqual([t["title"] for t in found], ["One", "Two"])


class Fitting(unittest.TestCase):
    def test_never_over_capacity(self):
        chosen = cd.fit([song(f"Song {i}", 200 + i * 7) for i in range(60)], [], "80", 2)
        self.assertLessEqual(cd.disc_sectors(chosen, 2), cd.CAPACITY["80"])
        self.assertGreater(cd.disc_sectors(chosen, 2), cd.CAPACITY["80"] * 0.95)

    def test_track_limit_artist_limit_and_duplicates(self):
        self.assertEqual(len(cd.fit([song(f"S{i}", 5) for i in range(150)], [], "80", 0)), 99)
        self.assertEqual(len(cd.fit([song(f"S{i}") for i in range(9)], [], "80", 0, per_artist=3)), 3)
        self.assertEqual(cd.fit([song("Same")], [song("Same")], "80", 0), [])


class Building(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.music = self.dir / "music"
        self.music.mkdir()
        patch = mock.patch.object(cd, "CACHE", self.dir / "cache.json")
        patch.start()
        self.addCleanup(patch.stop)

    def tone(self, name, seconds, volume, *options, **tags):
        meta = [x for k, v in tags.items() for x in ("-metadata", f"{k}={v}")]
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        f"sine=440:duration={seconds}:sample_rate=48000,volume={volume}", *options, *meta,
                        str(self.music / name)], check=True)

    def scan(self):
        library = cd.Library()
        library.scan([str(self.music)])
        return library

    def test_image(self):
        self.tone("a.mp3", 6.3, 2, title='Quote "Ä"', artist="Beyoncé", genre="Pop")
        self.tone("02 - Someone - Untagged.flac", 2, 0.2, "-ac", "2")
        (self.music / "broken.mp3").write_bytes(b"nope")
        library = self.scan()
        self.assertEqual((len(library.tracks), library.unreadable), (2, 1))
        self.assertIsNotNone(library.match("Someone", "Untagged"))
        out = self.dir / "out"
        result = cd.build(library.tracks, "Mix: 1", "80", 2, True, True, out)
        folder = Path(result["folder"])
        cue = (folder / "Mix_ 1.cue").read_text("ascii")
        self.assertIn('PERFORMER "Beyonce"', cue)
        self.assertIn("TITLE \"Quote 'A'\"", cue)
        with wave.open(str(folder / re.search(r'FILE "(.+)" WAVE', cue)[1])) as image:
            self.assertEqual((image.getnchannels(), image.getsampwidth(), image.getframerate()), (2, 2, 44100))
            self.assertEqual(image.getnframes(), result["sectors"] * 588)
        indexes = [int(m) * 4500 + int(s) * 75 + int(f)
                   for m, s, f in re.findall(r"INDEX \d\d (\d\d):(\d\d):(\d\d)", cue)]
        self.assertEqual(indexes[0], 0)
        self.assertEqual(indexes[2] - indexes[1], 150)
        self.assertGreaterEqual(result["sectors"] - indexes[2], 300)
        self.assertEqual(len(list((folder / "tracks").iterdir())), 2)
        levels = [cd.loudness_gain(p) for p in (folder / "tracks").iterdir()]
        self.assertLess(abs(levels[0] - levels[1]), 1)
        self.assertTrue(cd.build(library.tracks, "Mix: 1", "80", 0, False, False, out)["folder"].endswith("(2)"))

    def test_refuses_overlong_and_cleans_up_after_failure(self):
        with self.assertRaisesRegex(cd.UserError, "too long"):
            cd.build([song("Long", 4900)], "x", "80", 0, False, False, self.dir / "out")
        self.tone("a.wav", 5, 1, title="T", artist="A")
        track = {**self.scan().tracks[0], "seconds": 60}  # claims more audio than it holds
        with self.assertRaisesRegex(cd.UserError, "damaged"):
            cd.build([track], "x", "80", 0, False, False, self.dir / "out")
        self.assertEqual(list((self.dir / "out").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
