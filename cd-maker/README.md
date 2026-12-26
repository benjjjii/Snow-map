# CD Maker

Plan a playlist from an artist, a genre or a list of tracks, fit it to a blank CD, and build an image you can burn for an ordinary CD player. It runs on your own computer, in your browser.

## What it can use as audio

CD Maker burns **audio files you have**: MP3, M4A/AAC, FLAC, WAV, AIFF, OGG, Opus and WMA. Good sources are Bandcamp, the iTunes Store, Amazon's MP3 store, and CDs you own that you've ripped.

It doesn't record or download from Spotify, YouTube or other streaming services. Their downloads are locked to their own apps, and their terms don't allow copying. You can still use your streaming playlists to **plan** a CD. Connect Spotify directly (below), or open a CSV exported with a tool such as TuneMyMusic (YouTube Music and others). Songs you have are matched to your files. The rest get shop links.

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

## Free music

Choose Build from > Free music and type a genre or artist. CD Maker searches the Internet Archive's [Netlabels collection](https://archive.org/details/netlabels) and fills the CD with songs released under Creative Commons licences or in the public domain. Search again for a different mix.

Use the Listen links to try the songs, remove any you don't like, then press **Download free songs** and build the CD as usual. Songs are saved in `Music/CD Maker Free Music`, where `sources.txt` lists where each one came from and its licence. Check the licence before you sell, share or change the music.

These are independent artists, so broad genres (ambient, electronic, jazz, rock) work best. You won't find chart hits.

## Connect Spotify

This reads the **track lists** of your playlists and Liked Songs. It doesn't get the audio.

Spotify asks each person to register their own free "app", and since February 2026 the app's owner needs **Spotify Premium**. You do this once:

1. Open the [Spotify dashboard](https://developer.spotify.com/dashboard), sign in and choose Create app.
2. Add the Redirect URI `http://127.0.0.1:8765/callback`, exactly as written, and tick Web API.
3. In CD Maker, choose Build from > My Spotify playlists, paste the app's Client ID and connect. The Client Secret isn't needed.

Then pick a playlist and choose Fill the CD. You can limit it to songs you have files for, pick at random, or save the playlist as a CSV.

- Spotify only shares playlists you **own or collaborate on**. For any other, including ones Spotify makes for you, copy the songs into a new playlist of your own.
- To let someone else in your home connect their account, add them under User Management in the dashboard.
- Your sign-in is stored in `.config/cd-maker/spotify.json` in your home folder. Disconnect deletes it. You can also remove access on Spotify's account page, under Apps.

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
