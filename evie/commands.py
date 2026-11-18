"""Offline command router. Returns a reply string, or None to hand over to the AI."""
from __future__ import annotations

import re
import webbrowser
from datetime import datetime
from urllib.parse import quote_plus

from .apps import AppIndex
from .config import DEFAULT_SITES, Config
from .keystore import get_api_key

_ON = ("enable", "start", "turn on", "activate", "switch to")
_OFF = ("disable", "stop", "turn off", "deactivate")

_FILLER = re.compile(r"\b(please|evie|hey|could you|can you|would you)\b")
# Order matters: "play next" must be 'next', not a YouTube search for the word "next".
_MEDIA_INTENTS = [
    ("nexttrack", re.compile(
        r"^(?:(?:play|go to|skip to|skip) )?(?:the )?next(?: (?:song|track|video|one|episode))?$"
        r"|^skip(?: (?:this|it|that))?(?: (?:song|track|video|one|ahead))?$")),
    ("prevtrack", re.compile(
        r"^(?:(?:play|go to|go back to) )?(?:the )?(?:previous|last)(?: (?:song|track|video|one|episode))?$"
        r"|^(?:go )?back$|^replay$")),
    ("playpause", re.compile(
        r"^(?:pause|resume|unpause|continue|play|stop)(?: (?:the )?(?:music|song|track|video|playback|it|this))?$"
        r"|^(?:start|play) (?:the )?music$")),
    ("volumemute", re.compile(r"^(?:un)?mute(?: (?:it|this|the (?:sound|music|volume)|sound))?$")),
]
_VOL_UP = re.compile(r"^(?:volume up|louder|(?:turn|pump) (?:it )?up|(?:turn up|raise|increase) the volume"
                     r"|(?:increase|raise) volume|more volume)$")
_VOL_DOWN = re.compile(r"^(?:volume down|quieter|softer|(?:turn|bring) (?:it )?down|(?:turn down|lower|decrease) "
                       r"the volume|(?:decrease|lower) volume|less volume)$")


def _press(key: str, presses: int = 1) -> None:
    import pyautogui
    pyautogui.press(key, presses=presses)


_OPEN_RE = re.compile(r"^(?:please )?(?:open|launch|go to|take me to)\s+(.+)$")
_PLAY_RE = re.compile(r"^(?:please )?play\s+(.+)$")
_SEARCH_RE = re.compile(r"^(?:search|google|look up)(?: for)?\s+(.+)$")
_DOMAIN_RE = re.compile(r"^(?:https?://)?(?:www\.)?[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|io|in|co|ai|dev|app|edu|gov|me|tv|gg|xyz)(?:/\S*)?$")


class CommandRouter:
    def __init__(self, cfg: Config, gestures, apps: AppIndex | None = None):
        self.cfg = cfg
        self.gestures = gestures
        self.apps = apps if apps is not None else AppIndex()

    @property
    def _addr(self) -> str:
        return self.cfg.address_as

    def handle(self, text: str) -> str | None:
        t = " ".join(text.lower().strip(" .!?,").split())
        if not t:
            return None
        for fn in (self._gesture, self._media, self._time, self._open, self._play, self._search):
            reply = fn(t)
            if reply is not None:
                return reply
        return None

    # ---- gestures -------------------------------------------------------
    def _gesture(self, t: str) -> str | None:
        if "volume" in t:
            mode = "volume"
        elif any(w in t for w in ("mouse", "cursor", "gesture")):
            mode = "mouse"
        else:
            return None
        if any(w in t for w in _OFF):
            self.gestures.stop()
            return f"Gesture control off, {self._addr}."
        if any(w in t for w in _ON):
            fresh = self.gestures.start(mode)
            if fresh:
                return f"Starting the camera, {self._addr}. Watch the orb - I'll chime when it's ready."
            return f"Switched to {mode} control, {self._addr}."
        return None

    # ---- media keys (work with YouTube, Spotify, VLC... whatever is playing) ----
    def _media(self, t: str) -> str | None:
        m = " ".join(_FILLER.sub(" ", t).split())
        for key, rx in _MEDIA_INTENTS:
            if rx.match(m):
                _press(key)
                return "Okay."
        if _VOL_UP.match(m):
            _press("volumeup", 5)
            return "Okay."
        if _VOL_DOWN.match(m):
            _press("volumedown", 5)
            return "Okay."
        return None

    # ---- small offline answers -----------------------------------------
    def _time(self, t: str) -> str | None:
        if t.startswith(("what time", "what's the time", "what is the time", "tell me the time")):
            return f"It's {datetime.now():%I:%M %p}, {self._addr}."
        if t.startswith(("what's the date", "what is the date", "what day")):
            return f"It's {datetime.now():%A, %d %B %Y}, {self._addr}."
        return None

    # ---- open anything ----------------------------------------------------
    @property
    def _sites(self) -> dict:
        return {**DEFAULT_SITES, **self.cfg.sites}          # new built-ins reach old config files too

    def _user_site(self, name: str) -> str | None:
        """A shortcut the USER customised in config (differs from the built-in default)."""
        url = self.cfg.sites.get(name)
        return url if url and url != DEFAULT_SITES.get(name) else None

    def _open(self, t: str) -> str | None:
        m = _OPEN_RE.match(t)
        if not m:
            # "open up" is a wake phrase, so "open up youtube" arrives as just "youtube"
            return self._open_target(t, only_sites=True)
        name = m.group(1)
        if name.startswith("up "):
            name = name[3:]
        return self._open_target(name.removeprefix("the ").strip())

    def _open_target(self, name: str, only_sites: bool = False) -> str | None:
        name = re.sub(r"\s+dot\s+", ".", name)                  # "openai dot com" -> "openai.com"
        sites = self._sites
        if only_sites:
            if name in sites:
                webbrowser.open(sites[name])
                return f"Opening {name}."
            return None

        # 1. a shortcut the user set up themselves always wins
        url = self._user_site(name)
        if url:
            webbrowser.open(url)
            return f"Opening {name}."
        # 2. an address they said out loud
        if _DOMAIN_RE.match(name.replace(" ", "")):
            addr = name.replace(" ", "")
            webbrowser.open(addr if addr.startswith("http") else f"https://{addr}")
            return f"Opening {addr}."
        # 3. an installed app (classic or Store)
        entry = self.apps.find(name)
        if entry:
            try:
                self.apps.launch(entry)
                return f"Opening {entry[0]}."
            except Exception as e:
                print(f"[open] couldn't launch {entry[0]}: {e}")
        # 4. a well-known website
        if name in sites:
            webbrowser.open(sites[name])
            return f"Opening {name}."
        # 5. never a dead end: show web results
        webbrowser.open("https://www.google.com/search?q=" + quote_plus(name))
        return f"I couldn't find {name} on this PC, so I searched the web for it."

    def _search(self, t: str) -> str | None:
        m = _SEARCH_RE.match(t)
        if not m:
            return None
        webbrowser.open("https://www.google.com/search?q=" + quote_plus(m.group(1)))
        return f"Searching for {m.group(1)}."

    def _play(self, t: str) -> str | None:
        m = _PLAY_RE.match(t)
        if not m:
            return None
        song = m.group(1).removesuffix(" on youtube").strip()
        url = self._youtube_first_result(song) or (
            "https://www.youtube.com/results?search_query=" + quote_plus(song)
        )
        webbrowser.open(url)
        return f"Playing {song} on YouTube."

    @staticmethod
    def _youtube_first_result(query: str) -> str | None:
        """Optional: with a YouTube API key, jump straight to the top result.
        Without one we just open the search page, so no key is required."""
        key = get_api_key("youtube")
        if not key:
            return None
        try:
            import googleapiclient.discovery as gd
            yt = gd.build("youtube", "v3", developerKey=key)
            resp = yt.search().list(q=query, part="snippet", type="video", maxResults=1).execute()
            items = resp.get("items")
            if items:
                return f"https://www.youtube.com/watch?v={items[0]['id']['videoId']}"
        except Exception as e:
            print(f"[youtube] {e}")
        return None
