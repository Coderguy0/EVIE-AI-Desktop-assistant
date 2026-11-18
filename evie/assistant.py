from __future__ import annotations

import threading
import time
from datetime import datetime

from .ai import AIAuthError, AIBusyError, AIError, AIOfflineError, create_provider
from .apps import AppIndex
from .commands import CommandRouter
from .config import DATA_DIR, LOG_PATH, Config
from .gestures.engine import GestureEngine
from .speech import Speaker, create_listener
from .ui import NullUI, Overlay

SLEEP_WORDS = {"exit", "close", "standby", "stand by", "go to sleep", "that's all", "thanks", "thank you"}
QUIT_WORDS = {"goodbye", "shut down", "quit", "shut down evie", "goodbye evie"}


def _greeting() -> str:
    h = datetime.now().hour
    return "Good morning" if h < 12 else "Good afternoon" if h < 18 else "Good evening"


class Assistant:
    def __init__(self, cfg: Config, voice: bool = True):
        self.cfg = cfg
        self.speaker = Speaker(cfg.speech_rate, mute=not voice)
        self.listener = None
        self.ui = NullUI()
        self.gestures = GestureEngine(cfg)
        self.apps = AppIndex()
        self.router = CommandRouter(cfg, self.gestures, self.apps)
        self._running = True
        self._in_session = False
        self._wake = threading.Event()         # set by clicking the orb

        self.ai = None
        self.ai_error: str | None = None
        try:
            self.ai = create_provider(cfg)
            if self.ai:
                self.ai.on_model_change = self._remember_model
        except AIError as e:
            self.ai_error = str(e)
            print(f"[ai] {e}")

    # ---- startup ---------------------------------------------------------
    def boot(self, ui: bool = True) -> None:
        """Start the background helpers: status orb, installed-app list, vision preload."""
        if ui and self.cfg.show_overlay:
            pos = (self.cfg.overlay_x, self.cfg.overlay_y) if self.cfg.overlay_x >= 0 else None
            orb = Overlay(self.cfg.wake_phrases[0], pos, on_quit=self.shutdown,
                          on_click=self._wake.set, on_move=self._remember_position)
            if orb.start():
                self.ui = orb
                self.gestures.ui = orb
        self.apps.start()
        if self.cfg.preload_gestures:
            self.gestures.preload()

    def shutdown(self) -> None:
        self._running = False
        self._wake.set()
        threading.Thread(target=self.gestures.stop, daemon=True).start()

    # ---- main loops -----------------------------------------------------
    def run(self) -> None:
        """Background mode: idle -> wake phrase (or orb click) -> command session -> idle."""
        self.ui.set_state("starting", "Starting up...")
        try:
            self.listener = create_listener(self.cfg)
        except Exception as e:
            print(f"[voice] couldn't start the microphone/speech engine: {e}")
            self.ui.flash("Microphone problem - see console")
            time.sleep(4)
            return
        self.listener.on_level = self.ui.set_level
        self._say(f"{self.cfg.assistant_name} online.")
        print("Calibrating microphone...")
        self.ui.set_state("starting", "Calibrating mic...")
        self.listener.calibrate()
        print(f"Waiting for wake phrase: {self.cfg.wake_phrases}  (Ctrl+C to quit, or click the orb)")
        self._go_standby()
        try:
            while self._running:
                heard = self.listener.listen(timeout=4, phrase_limit=5)
                if not self._running:
                    break
                if self._wake.is_set():
                    self._wake.clear()
                    self._session("")
                    self._go_standby()
                    continue
                if not heard:
                    continue
                phrase = self._match_wake(heard)
                if phrase:
                    self._session(heard.split(phrase, 1)[1].strip(" ,.!?"))
                    self._go_standby()
        except KeyboardInterrupt:
            pass
        finally:
            self.gestures.stop()
            self.ui.stop()

    def run_text(self) -> None:
        """Dev mode: type commands, no mic or wake phrase."""
        print("Type commands. 'quit' to exit.")
        while self._running:
            try:
                text = input("you> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not text:
                continue
            if text.lower() in QUIT_WORDS | {"exit"}:
                break
            self._handle(text)
        self.gestures.stop()

    # ---- internals --------------------------------------------------------
    def _go_standby(self) -> None:
        self._in_session = False
        self.ui.set_state("standby")

    def _say(self, text: str) -> None:
        self.ui.set_state("speaking")
        try:
            self.speaker.say(text)
        finally:
            self.ui.set_state("listening" if self._in_session else "standby")

    def _match_wake(self, heard: str) -> str | None:
        for phrase in self.cfg.wake_phrases:
            if phrase.lower() in heard:
                return phrase.lower()
        return None

    def _session(self, first_command: str) -> None:
        addr = self.cfg.address_as
        self._in_session = True
        self._wake.clear()
        self.ui.set_state("listening")
        if first_command:
            self._handle(first_command)
        else:
            self._say(f"{_greeting()} {addr}, how can I help?")

        # Stay awake until you say "standby" - or until `session_timeout` seconds pass with
        # nothing heard. Anything recognised (even a misheard phrase) resets the clock.
        deadline = time.monotonic() + self.cfg.session_timeout
        while self._running and time.monotonic() < deadline:
            text = self.listener.listen(timeout=5, phrase_limit=8)
            if not text:
                continue
            deadline = time.monotonic() + self.cfg.session_timeout
            norm = text.strip(" .!?,")
            if norm in QUIT_WORDS:
                self._say(f"Goodbye {addr}, have a nice day.")
                self._running = False
                return
            if norm in SLEEP_WORDS:
                self._say(f"Understood {addr}. I'll be on standby.")
                return
            self._handle(text)
        if self._running:
            self._say(f"Standing by, {addr}. Say '{self.cfg.wake_phrases[0]}' when you need me.")

    def _handle(self, text: str) -> None:
        self.ui.set_state("thinking", f'"{text[:26]}"')
        try:
            reply = self.router.handle(text)
        except Exception as e:      # one broken command must never take the assistant down
            import traceback
            traceback.print_exc()
            reply = f"Sorry {self.cfg.address_as}, that command failed: {e.__class__.__name__}."
        if reply is None:
            reply = self._ask_ai(text)
        self._log(text, reply)
        self._say(reply)

    def _ask_ai(self, text: str) -> str:
        addr = self.cfg.address_as
        if self.ai is None:
            why = self.ai_error or "no AI model is connected yet"
            return f"Sorry {addr}, I can't answer that - {why}."
        try:
            return self.ai.ask(text)
        except AIAuthError as e:
            print(f"[ai] {e}")
            return f"My API key was rejected, {addr}. Run setup to update it."
        except AIBusyError as e:
            print(f"[ai] {e}")
            return f"The AI service is busy right now, {addr}. Please try again in a moment."
        except AIOfflineError as e:
            print(f"[ai] {e}")
            return f"I can't reach the AI service, {addr}. Are we online?"
        except AIError as e:
            print(f"[ai] {e}")
            return f"Sorry {addr}, my AI backend isn't responding."

    # ---- remembered settings ----------------------------------------------
    def _remember_model(self, model: str) -> None:
        self.cfg.ai_model = model
        self.cfg.save()

    def _remember_position(self, x: int, y: int) -> None:
        self.cfg.overlay_x, self.cfg.overlay_y = x, y
        self.cfg.save()

    def _log(self, command: str, response: str) -> None:
        if not self.cfg.log_conversations:
            return
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"User: {command}\n{self.cfg.assistant_name}: {response}\n\n")
