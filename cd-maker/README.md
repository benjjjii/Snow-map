# CD Maker

Plan a playlist from an artist, a genre or a list of tracks, fit it to a blank CD, and build an image you can burn for an ordinary CD player. It runs on your own computer, in your browser.

## What it can use as audio

CD Maker burns **audio files you have**: MP3, M4A/AAC, FLAC, WAV, AIFF, OGG, Opus and WMA. Good sources are Bandcamp, the iTunes Store, Amazon's MP3 store, and CDs you own that you've ripped.

It doesn't record or download from Spotify, YouTube or other streaming services. Their downloads are locked to their own apps, and their terms don't allow copying. You can still use your streaming playlists to **plan** a CD: export one as CSV with a tool such as Exportify (Spotify) or TuneMyMusic (YouTube Music and others), then open it in CD Maker. Songs you have are matched to your files. The rest get shop links.

## Set up

You need Python 3.10 or newer and ffmpeg.

| | Install |
|---|---|
| Windows | `winget install Python.Python.3.13` and `winget install Gyan.FFmpeg`, then open a new terminal |
| Mac | `brew install python ffmpeg` |
| Linux | `sudo apt install python3 ffmpeg` |

Then, in this folder, run `python3 cd_maker.py` (`py cd_maker.py` on Windows). The page opens at http://127.0.0.1:8765/.

## Make a CD

1. **Scan** the folders your music is in.
2. **Choose songs.** Artist and genre fill the disc for you, with up to 3 songs per artist each time you fill by genre. Reorder or remove anything you like.
3. **Get missing songs.** Anything marked "Needs a file" has shop links. Save the files in your music folder and scan again.
4. **Build.** Your CD goes in `CD Images` in your home folder, with a `.wav`, a `.cue` and a printable track list. Allow about 850 MB of disk space, or twice that with separate tracks.

## Burn it

Use a blank **CD-R**. Many players can't read CD-RW, and DVDs won't work. Pick a moderate speed such as 16x.

- **Windows:** in [ImgBurn](https://www.imgburn.com/), choose "Write image file to disc" and select the `.cue` file.
- **Mac:** tick "Also save each track as a WAV" before building. Add the `tracks` folder to a playlist in Music, then use File > Burn Playlist to Disc and choose Audio CD. Set the gap to match the one you chose.
- **Linux:** open the `.cue` file in K3b, or run `cdrdao write "My CD.cue"` from the CD's folder.

Keep the `.cue` and `.wav` together and don't rename them. An audio CD can't be stored as an `.iso`; WAV + CUE is the equivalent.

## How it fits the disc

Audio CDs are limited by playing time, not by the size of your files. CD Maker counts CD sectors (75 a second), includes the gaps, keeps 10 seconds spare because blanks vary, and stops at 99 tracks. It checks again using the real decoded audio while building.

## Tests

`python3 -m unittest` (needs ffmpeg).
