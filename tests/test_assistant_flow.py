import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evie.ai import AIAuthError, AIBusyError, AIOfflineError
from evie.assistant import Assistant
from evie.config import Config
from evie.gestures.engine import GestureEngine


class RecordingUI:
    def __init__(self): self.states, self.levels = [], []
    def set_state(self, state, caption=None): self.states.append((state, caption))
    def set_level(self, level): self.levels.append(level)
    def set_gesture(self, text, busy=False): pass
    def flash(self, text, seconds=3.5): pass
    def stop(self): pass


class ScriptedListener:
    """Plays back phrases; None = silence. After the script ends it shuts the assistant down."""
    def __init__(self, assistant, script):
        self.assistant, self.script, self.on_level = assistant, list(script), None
    def calibrate(self, *a, **k): pass
    def listen(self, timeout=5, phrase_limit=6):
        if not self.script:
            self.assistant.shutdown()
            return None
        return self.script.pop(0)


def make(script, voice=False):
    cfg = Config()
    cfg.ai_provider = "none"
    cfg.wake_phrases = ["hello"]
    cfg.log_conversations = False
    a = Assistant(cfg, voice=voice)
    a.gestures = mock.MagicMock()
    a.router.gestures = a.gestures
    a.ui = RecordingUI()
    a.listener = ScriptedListener(a, script)
    return a


def run(a):
    with mock.patch("evie.assistant.create_listener", return_value=a.listener), \
         mock.patch("evie.commands.webbrowser.open") as web, \
         mock.patch("evie.commands._press") as press:
        a.run()
    return web, press


class TestFlow(unittest.TestCase):
    def test_wake_command_media_ai_standby(self):
        a = make([None, "hello open facebook", "pause the music", "why is the sky blue", "standby"])
        a.ai = mock.MagicMock()
        a.ai.ask.return_value = "Rayleigh scattering, sir."
        web, press = run(a)
        web.assert_called_with("https://www.facebook.com/")
        press.assert_called_with("playpause")
        a.ai.ask.assert_called_once_with("why is the sky blue")
        seq = [s for s, _ in a.ui.states]
        for expected in ("starting", "standby", "listening", "thinking", "speaking"):
            self.assertIn(expected, seq)
        self.assertEqual(seq[-1], "standby")                       # ends back in standby
        # while a command is being handled the orb shows what was heard
        self.assertIn(("thinking", '"open facebook"'), a.ui.states)
        a.gestures.stop.assert_called()

    def test_mic_level_is_wired_to_the_orb(self):
        a = make([])
        run(a)
        self.assertEqual(a.listener.on_level, a.ui.set_level)

    def test_orb_click_wakes_without_a_wake_phrase(self):
        a = make(["what time is it", "standby"])
        a._wake.set()                                              # user clicked the orb
        run(a)
        self.assertIn(("listening", None), a.ui.states)
        self.assertEqual(a.listener.script, [])                    # both phrases consumed inside the session

    def test_session_survives_a_long_silence(self):
        # the old bug: 3 silent listens (~20 s) ended the session; now only session_timeout does
        a = make(["hello", None, None, None, None, "open youtube", "standby"])
        web, _ = run(a)
        web.assert_called_with("https://www.youtube.com/")

    def test_friendly_ai_errors(self):
        a = make([])
        a.ai = mock.MagicMock()
        for exc, fragment in ((AIBusyError("503"), "busy"), (AIAuthError("x"), "key was rejected"),
                              (AIOfflineError("x"), "can't reach")):
            a.ai.ask.side_effect = exc
            self.assertIn(fragment, a._ask_ai("hi"))

    def test_no_ai_configured_is_explained_not_faked(self):
        a = make([])
        self.assertIn("no AI model", a._ask_ai("hi"))

    def test_model_change_is_persisted(self):
        a = make([])
        with mock.patch.object(Config, "save") as save:
            a._remember_model("gemini-3.8-flash")
        self.assertEqual(a.cfg.ai_model, "gemini-3.8-flash")
        save.assert_called_once()


class TestEngineStart(unittest.TestCase):
    def test_start_reports_instantly_and_says_whether_it_was_fresh(self):
        ui = mock.MagicMock()
        eng = GestureEngine(Config(), ui)
        with mock.patch.object(GestureEngine, "_run"):
            self.assertTrue(eng.start("mouse"))
            ui.set_gesture.assert_called_with("Starting camera...", busy=True)   # before any slow import
        with mock.patch.object(GestureEngine, "running", new=True):
            self.assertFalse(eng.start("volume"))                  # already running: just switches mode
        self.assertEqual(eng.mode, "volume")


if __name__ == "__main__":
    unittest.main()
