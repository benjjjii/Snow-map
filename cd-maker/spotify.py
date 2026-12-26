"""Read track lists (never audio) from the user's own Spotify account, through the official Web API.

Uses the Authorization Code with PKCE flow, so there is no client secret to look after.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ACCOUNTS = "https://accounts.spotify.com"
API = "https://api.spotify.com/v1"
SCOPES = "playlist-read-private playlist-read-collaborative user-library-read"
SETTINGS = Path.home() / ".config" / "cd-maker" / "spotify.json"
PAGE = 50
LIKED = "liked"


class SpotifyError(Exception):
    """A problem to show to the user as it is."""


class Spotify:
    def __init__(self, redirect):
        self.redirect = redirect
        self.error = ""
        self.pending = None  # (state, verifier, client ID) while the user is signing in
        self.access, self.expires = "", 0
        self.lock = threading.RLock()
        try:
            saved = json.loads(SETTINGS.read_text("utf-8"))
        except (OSError, ValueError):
            saved = {}
        self.client_id, self.refresh = saved.get("client_id", ""), saved.get("refresh", "")

    def status(self):
        return {"connected": bool(self.refresh), "client_id": self.client_id,
                "redirect": self.redirect, "error": self.error}

    def save(self):
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        # The refresh token is a sign-in, so only this user may read the file.
        with open(os.open(SETTINGS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
            json.dump({"client_id": self.client_id, "refresh": self.refresh}, file)

    def disconnect(self):
        with self.lock:
            self.refresh = self.access = self.error = ""
            self.save()

    # ----- signing in -----

    def login_url(self, client_id):
        client_id = client_id.strip()
        if not re.fullmatch(r"[0-9a-zA-Z]{32}", client_id):
            raise SpotifyError("That doesn't look like a Client ID. It's 32 letters and numbers, "
                               "on your app's page in the Spotify dashboard.")
        state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(64)
        self.pending, self.error = (state, verifier, client_id), ""
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return f"{ACCOUNTS}/authorize?" + urllib.parse.urlencode({
            "client_id": client_id, "response_type": "code", "redirect_uri": self.redirect, "scope": SCOPES,
            "state": state, "code_challenge_method": "S256", "code_challenge": challenge})

    def finish_login(self, query):
        """Handle Spotify sending the browser back. Problems are kept for the page to show."""
        answer = dict(urllib.parse.parse_qsl(query))
        with self.lock:
            pending = self.pending
            if not pending or not secrets.compare_digest(answer.get("state", "").encode(), pending[0].encode()):
                self.error = "That Spotify sign-in had expired. Please connect again."
                return
            self.pending = None
            if "code" not in answer:
                self.error = "Spotify sign-in was cancelled."
                return
            try:
                self._token({"grant_type": "authorization_code", "code": answer["code"],
                             "redirect_uri": self.redirect, "client_id": pending[2], "code_verifier": pending[1]})
                self.client_id, self.error = pending[2], ""
                self.save()
            except (SpotifyError, OSError) as error:
                self.error = str(error)

    def _token(self, form):
        request = urllib.request.Request(f"{ACCOUNTS}/api/token", urllib.parse.urlencode(form).encode())
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                token = json.load(response)
        except urllib.error.HTTPError as error:
            if error.code in (400, 401):
                self.refresh = self.access = ""
                raise SpotifyError("Spotify didn't accept the sign-in. Please connect again.") from error
            raise SpotifyError(f"Spotify sign-in is having problems (error {error.code}). Try again later.") from error
        except (OSError, ValueError) as error:
            raise SpotifyError("Couldn't reach Spotify. Check your connection.") from error
        self.access = token["access_token"]
        self.expires = time.time() + token.get("expires_in", 3600) - 60
        self.refresh = token.get("refresh_token") or self.refresh

    # ----- reading playlists -----

    def _get(self, path, **query):
        for attempt in range(4):
            with self.lock:
                if not self.refresh:
                    raise SpotifyError("Connect to Spotify first.")
                if not self.access or time.time() >= self.expires:
                    self._token({"grant_type": "refresh_token", "refresh_token": self.refresh,
                                 "client_id": self.client_id})
                    self.save()  # Spotify may have replaced the refresh token
                access = self.access
            request = urllib.request.Request(f"{API}{path}?{urllib.parse.urlencode(query)}",
                                             headers={"Authorization": f"Bearer {access}"})
            try:
                with urllib.request.urlopen(request, timeout=20) as response:
                    return json.load(response)
            except urllib.error.HTTPError as error:
                if error.code == 401:
                    self.access = ""
                elif error.code == 429:
                    wait = error.headers.get("Retry-After", "5")
                    wait = int(wait) if wait.isdigit() else 5
                    if wait > 30:
                        raise SpotifyError(f"Spotify has asked us to slow down. Try again in "
                                           f"{wait // 60 + 1} minutes.") from error
                    time.sleep(wait)
                elif error.code == 403:
                    raise SpotifyError("Spotify refused. The app's owner needs Spotify Premium, your account must be "
                                       "allowed to use the app in the dashboard, and only playlists you own or "
                                       "collaborate on can be read.") from error
                else:
                    raise SpotifyError(f"Spotify had a problem (error {error.code}). Try again later.") from error
            except (OSError, ValueError) as error:
                raise SpotifyError("Couldn't reach Spotify. Check your connection.") from error
        raise SpotifyError("Spotify kept refusing the request. Try disconnecting and connecting again.")

    def _pages(self, path):
        offset = 0
        while True:
            page = self._get(path, limit=PAGE, offset=offset)
            yield from page.get("items") or []
            if not page.get("next"):
                return
            offset += PAGE

    def playlists(self):
        me = self._get("/me")["id"]
        found = [{"id": LIKED, "name": "Liked Songs", "count": None, "readable": True}]
        for playlist in self._pages("/me/playlists"):
            if playlist:
                # "items" was called "tracks" before February 2026.
                count = playlist.get("items") or playlist.get("tracks") or {}
                found.append({"id": playlist["id"], "name": playlist.get("name") or "Untitled",
                              "count": count.get("total"),
                              "readable": bool(playlist.get("collaborative")) or
                              (playlist.get("owner") or {}).get("id") == me})
        return found

    def tracks(self, playlist_id):
        if playlist_id == LIKED:
            path = "/me/tracks"
        elif re.fullmatch(r"[0-9A-Za-z]+", playlist_id):
            path = f"/playlists/{playlist_id}/items"
        else:
            raise SpotifyError("Choose a playlist first.")
        found = []
        for entry in self._pages(path):
            # Playlist entries hold "item" (formerly "track"); Liked Songs entries hold "track".
            track = next((entry[k] for k in ("item", "track") if isinstance(entry.get(k), dict)), None) if entry else None
            # Removed songs come back empty, and podcasts aren't songs.
            if not track or not track.get("name") or track.get("type", "track") != "track":
                continue
            artists = [a["name"] for a in track.get("artists") or [] if a.get("name")]
            found.append({"title": track["name"], "artist": artists[0] if artists else "", "artists": artists,
                          "album": (track.get("album") or {}).get("name") or "",
                          "seconds": (track.get("duration_ms") or 0) / 1000})
        return found
