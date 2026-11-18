from __future__ import annotations

import json
import math
import time
from array import array
from pathlib import Path


def rms_level(data: bytes) -> float:
    """16-bit mono PCM chunk -> 0..1 loudness (for the orb). Pure Python: works on any Python version."""
    samples = array("h", data[: len(data) // 2 * 2])
    if not samples:
        return 0.0
    rms = math.sqrt(sum(x * x for x in samples) / len(samples))
    return min(1.0, max(0.0, (rms - 150) / 3000))


class Speaker:
    """Text-to-speech. Call only from the main thread (pyttsx3/COM is thread-sensitive)."""

    def __init__(self, rate: int = 175, mute: bool = False):
        self.rate = rate
        self.mute = mute
        self._engine = None

    def say(self, text: str) -> None:
        print(f"EVIE: {text}")
        if self.mute or not text:
            return
        if self._engine is None:
            import pyttsx3
            self._engine = pyttsx3.init()
            self._engine.setProperty("rate", self.rate)
        self._engine.say(text)
        self._engine.runAndWait()


class Listener:
    """Speech-to-text, online flavour: recognize_google SENDS AUDIO TO GOOGLE.
    Accurate and zero-setup. For private mode use VoskListener (offline)."""

    def __init__(self):
        import speech_recognition as sr
        self._sr = sr
        self.recognizer = sr.Recognizer()
        self.mic = sr.Microphone()
        self.on_level = None            # callback(0..1) fed while the mic is open (drives the orb)

    def _hook_level(self, source) -> None:
        cb = self.on_level
        if cb is None:
            return
        stream, orig = source.stream, source.stream.read

        def read(size, _orig=orig):
            data = _orig(size)
            try:
                cb(rms_level(data))
            except Exception:
                pass
            return data

        stream.read = read

    def calibrate(self, seconds: float = 1.0) -> None:
        with self.mic as source:
            self.recognizer.adjust_for_ambient_noise(source, duration=seconds)

    def _transcribe(self, audio) -> str:
        return self.recognizer.recognize_google(audio)

    def listen(self, timeout: float = 5, phrase_limit: float = 6) -> str | None:
        """Returns lowercase text, or None on silence / not understood / offline."""
        sr = self._sr
        try:
            with self.mic as source:
                self._hook_level(source)
                audio = self.recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
            text = (self._transcribe(audio) or "").strip().lower()
        except (sr.WaitTimeoutError, sr.UnknownValueError):
            return None
        except sr.RequestError as e:
            print(f"[mic] recognition service unavailable: {e}")
            time.sleep(2)   # don't spin while offline
            return None
        if text:
            print(f"[mic] heard: {text}")
        return text or None


class VoskListener(Listener):
    """Offline speech-to-text. Same microphone / silence detection as above,
    but the audio is transcribed on this PC and never leaves it."""

    def __init__(self, model_path: str):
        if not model_path or not Path(model_path).exists():
            raise FileNotFoundError(
                "Offline voice model not found. Run `python -m evie --setup` to download it."
            )
        super().__init__()
        from vosk import KaldiRecognizer, Model, SetLogLevel
        SetLogLevel(-1)
        self._KaldiRecognizer = KaldiRecognizer
        self._model = Model(str(model_path))

    def _transcribe(self, audio) -> str:
        rec = self._KaldiRecognizer(self._model, 16000)
        rec.AcceptWaveform(audio.get_raw_data(convert_rate=16000, convert_width=2))
        return json.loads(rec.FinalResult()).get("text", "")


def create_listener(cfg) -> Listener:
    if cfg.stt_engine == "vosk":
        return VoskListener(cfg.vosk_model_path)
    return Listener()
