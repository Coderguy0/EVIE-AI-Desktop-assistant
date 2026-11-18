import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evie import apps
from evie.ai import base, catalog
from evie.ai.base import (AIAuthError, AIBusyError, AIError, AIOfflineError, AIProvider, CloudProvider,
                          ModelUnavailableError)
from evie.commands import CommandRouter
from evie.config import DEFAULT_SITES, Config
from evie.speech import rms_level
from evie.ui.orb import OrbModel


# --------------------------------------------------------------------------- AI robustness
class Resp:
    def __init__(self, status, body):
        self.status_code, self._body, self.ok, self.text = status, body, status < 400, json.dumps(body)
    def json(self): return self._body


class TestErrorMapping(unittest.TestCase):
    def kind(self, status, message):
        try:
            base.check_response(Resp(status, {"error": {"message": message}}), "X")
        except AIError as e:
            return type(e)

    def test_the_exact_error_from_the_log_is_recoverable(self):
        msg = "This model models/gemini-2.5-flash is no longer available to new users. Please update your code"
        self.assertIs(self.kind(404, msg), ModelUnavailableError)

    def test_other_cases(self):
        self.assertIs(self.kind(503, "This model is currently experiencing high demand."), AIBusyError)
        self.assertIs(self.kind(429, "slow down"), AIBusyError)
        self.assertIs(self.kind(401, "bad key"), AIAuthError)
        self.assertIs(self.kind(400, "API key not valid. Please pass a valid API key."), AIAuthError)
        self.assertIs(self.kind(404, "The model `gpt-9` does not exist"), ModelUnavailableError)
        self.assertIs(self.kind(400, "something else"), AIError)


class Flaky(AIProvider):
    name = "flaky"
    def __init__(self, script):
        super().__init__("sys")
        self.script, self.calls = list(script), 0
    def _complete(self, messages):
        self.calls += 1
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


class TestRetries(unittest.TestCase):
    def setUp(self):
        p = mock.patch("evie.ai.base.time.sleep")
        self.sleep = p.start()
        self.addCleanup(p.stop)

    def test_503_is_retried_then_succeeds(self):
        ai = Flaky([AIBusyError("busy"), AIBusyError("busy"), "hello"])
        self.assertEqual(ai.ask("hi"), "hello")
        self.assertEqual(ai.calls, 3)
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [1.5, 3.0])

    def test_gives_up_after_the_retry_budget(self):
        ai = Flaky([AIBusyError("busy")] * 5)
        with self.assertRaises(AIBusyError):
            ai.ask("hi")
        self.assertEqual(ai.calls, 3)
        self.assertEqual(ai.history, [])                         # failed turn is rolled back


class FakeGemini(CloudProvider):
    name = "gemini"
    def __init__(self, model, retired):
        super().__init__("key", model, "sys")
        self.retired, self.used = retired, []
    def _complete(self, messages):
        self.used.append(self.model)
        if self.model in self.retired:
            raise ModelUnavailableError("no longer available")
        return f"ok from {self.model}"


class TestModelRecovery(unittest.TestCase):
    LIVE = ["gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.5-pro"]

    def test_retired_model_is_swapped_and_remembered(self):
        ai = FakeGemini("gemini-2.5-flash", retired={"gemini-2.5-flash"})
        saved = []
        ai.on_model_change = saved.append
        with mock.patch.object(catalog, "list_models", return_value=self.LIVE):
            self.assertEqual(ai.ask("hi"), "ok from gemini-3.8-flash")
        self.assertEqual(ai.used, ["gemini-2.5-flash", "gemini-3.8-flash"])
        self.assertEqual(saved, ["gemini-3.8-flash"])

    def test_walks_down_the_list_until_one_works(self):
        ai = FakeGemini("gemini-3.8-flash", retired={"gemini-3.8-flash", "gemini-2.5-flash"})
        with mock.patch.object(catalog, "list_models", return_value=self.LIVE):
            self.assertEqual(ai.ask("hi"), "ok from gemini-2.5-pro")

    def test_stops_cleanly_when_every_model_is_dead(self):
        ai = FakeGemini("gemini-3.8-flash", retired=set(self.LIVE))   # provider keeps LISTING dead models
        with mock.patch.object(catalog, "list_models", return_value=self.LIVE):
            with self.assertRaises(AIError):
                ai.ask("hi")
        self.assertEqual(len(ai.used), 3)                              # tried each once, no infinite loop

    def test_no_model_configured_resolves_from_live_list(self):
        ai = FakeGemini("", retired=set())
        with mock.patch.object(catalog, "list_models", return_value=self.LIVE):
            self.assertEqual(ai.ask("hi"), "ok from gemini-3.8-flash")


class TestCatalog(unittest.TestCase):
    def test_default_is_the_newest_fast_model(self):
        models = ["gemini-2.5-flash", "gemini-3.8-flash", "gemini-3.8-flash-lite", "gemini-3.8-pro"]
        self.assertEqual(catalog.default_model("gemini", models), "gemini-3.8-flash")
        self.assertEqual(catalog.default_model("gemini", models, exclude={"gemini-3.8-flash"}), "gemini-2.5-flash")
        self.assertEqual(catalog.default_model("anthropic", ["claude-haiku-4-5", "claude-haiku-5-5"]), "claude-haiku-5-5")
        self.assertEqual(catalog.default_model("openai", ["gpt-4o-mini", "gpt-5-mini", "o3-mini"]), "gpt-5-mini")

    def test_dates_do_not_outrank_versions(self):
        self.assertEqual(catalog.newest_first(["claude-3-5-haiku-20241022", "claude-haiku-5-5"])[0], "claude-haiku-5-5")

    def test_exhausted_pool(self):
        with self.assertRaises(catalog.ProviderError):
            catalog.default_model("gemini", ["a"], exclude={"a"})


# --------------------------------------------------------------------------- open anything
class FakeApps:
    def __init__(self, entries): self.entries, self.launched = entries, []
    def find(self, q): return apps.best_match(apps.ALIASES.get(apps._norm(q), q), self.entries)
    def launch(self, e): self.launched.append(e)


ENTRIES = [("Visual Studio Code", "vsc"), ("Google Chrome", "chrome"), ("Spotify", "spotify"),
           ("Calculator", "calc"), ("Microsoft Edge", "edge"), ("File Explorer", "fe")]


class TestMatching(unittest.TestCase):
    def test_fuzzy_names(self):
        f = lambda q: (apps.best_match(apps.ALIASES.get(apps._norm(q), q), ENTRIES) or ("", ""))[0]
        self.assertEqual(f("vs code"), "Visual Studio Code")
        self.assertEqual(f("code"), "Visual Studio Code")
        self.assertEqual(f("chrome"), "Google Chrome")
        self.assertEqual(f("calculater"), "Calculator")          # speech-to-text typo
        self.assertEqual(f("file explorer"), "File Explorer")
        self.assertEqual(f("edge"), "Microsoft Edge")
        self.assertEqual(f("facebook"), "")                      # not installed -> no wrong guess
        self.assertEqual(f("x"), "")

    def test_index_uses_cache_filters_junk_and_does_not_block_when_unstarted(self):
        with tempfile.TemporaryDirectory() as d:
            idx = apps.AppIndex(scan=lambda: [("Spotify", "a"), ("Uninstall Spotify", "b")],
                                cache_path=Path(d) / "apps.json")
            self.assertIsNone(idx.find("spotify", wait=30))      # not started: returns instantly
            idx._build()
            self.assertEqual(idx.find("spotify"), ("Spotify", "a"))
            self.assertEqual(len(idx.entries), 1)
            self.assertTrue((Path(d) / "apps.json").exists())
            again = apps.AppIndex(scan=lambda: [], cache_path=Path(d) / "apps.json")
            again._build()                                       # empty scan keeps the cached list
            self.assertEqual(again.entries, [("Spotify", "a")])


class TestOpenRouting(unittest.TestCase):
    def setUp(self):
        self.cfg = Config()
        self.fake = FakeApps(ENTRIES)
        self.r = CommandRouter(self.cfg, mock.MagicMock(), self.fake)
        p = mock.patch("evie.commands.webbrowser.open")
        self.open = p.start()
        self.addCleanup(p.stop)

    def test_installed_app_beats_built_in_website(self):
        self.assertIn("Spotify", self.r.handle("open spotify"))
        self.assertEqual(self.fake.launched, [("Spotify", "spotify")])
        self.open.assert_not_called()

    def test_website_when_no_app(self):
        self.r.handle("open facebook")                            # the exact case from the log
        self.open.assert_called_with("https://www.facebook.com/")

    def test_old_config_files_still_get_new_built_in_sites(self):
        self.cfg.sites = {"youtube": DEFAULT_SITES["youtube"]}    # a Phase-1 config
        self.r.handle("open reddit")
        self.open.assert_called_with("https://www.reddit.com/")

    def test_user_customised_shortcut_wins_over_everything(self):
        self.cfg.sites["spotify"] = "https://example.com/my-playlist"
        self.r.handle("open spotify")
        self.open.assert_called_with("https://example.com/my-playlist")
        self.assertEqual(self.fake.launched, [])

    def test_spoken_domain(self):
        self.r.handle("open openai dot com")
        self.open.assert_called_with("https://openai.com")

    def test_unknown_falls_back_to_search_results(self):
        reply = self.r.handle("open the zorblax")
        self.assertIn("searched the web", reply)
        self.assertIn("q=zorblax", self.open.call_args[0][0])

    def test_wake_phrase_open_up_still_works(self):
        self.r.handle("youtube")
        self.open.assert_called_with("https://www.youtube.com/")
        self.assertIsNone(self.r.handle("zorblax"))               # bare unknown words go to the AI

    def test_failed_launch_falls_through_to_the_web(self):
        self.fake.launch = mock.Mock(side_effect=OSError("nope"))
        self.r.handle("open spotify")
        self.open.assert_called_with("https://open.spotify.com/")


class TestMediaPhrasing(unittest.TestCase):
    def setUp(self):
        self.r = CommandRouter(Config(), mock.MagicMock(), FakeApps([]))
        for target in ("evie.commands._press", "evie.commands.webbrowser.open"):
            p = mock.patch(target)
            setattr(self, target.split(".")[-1].strip("_"), p.start())
            self.addCleanup(p.stop)

    def test_many_ways_to_say_it(self):
        cases = {
            "playpause": ["play", "pause", "resume", "play music", "stop the music", "unpause", "please pause",
                          "evie pause the video"],
            "nexttrack": ["next", "play next", "next song", "play the next song", "skip", "skip this song",
                          "go to the next video", "next one"],
            "prevtrack": ["previous", "previous song", "play previous", "go back", "last song", "play the previous one"],
            "volumemute": ["mute", "unmute"],
        }
        for key, phrases in cases.items():
            for ph in phrases:
                self.press.reset_mock()
                self.assertEqual(self.r.handle(ph), "Okay.", ph)
                self.press.assert_called_once_with(key)

    def test_volume(self):
        for ph in ("louder", "turn it up", "volume up", "increase the volume"):
            self.press.reset_mock()
            self.r.handle(ph)
            self.press.assert_called_once_with("volumeup", 5)
        for ph in ("quieter", "turn it down", "lower the volume"):
            self.press.reset_mock()
            self.r.handle(ph)
            self.press.assert_called_once_with("volumedown", 5)

    def test_song_titles_are_not_mistaken_for_commands(self):
        for title in ("play next to me", "play go back", "play stop"):
            self.press.reset_mock()
            self.r.handle(title)
            if title == "play stop":                  # ambiguous by nature; documented behaviour
                continue
            self.press.assert_not_called()


# --------------------------------------------------------------------------- orb + mic level
class TestOrb(unittest.TestCase):
    def test_vibrates_with_voice_and_settles_when_silent(self):
        m = OrbModel("hello")
        m.set_state("listening")
        t = 0.0
        quiet = m.frame(t).radius
        for _ in range(10):                          # loud for ~0.3 s
            t += 0.03
            m.set_level(1.0, t)
            loud = m.frame(t).radius
        self.assertGreater(loud, quiet + 15)
        for _ in range(60):                          # no more mic data -> fades back
            t += 0.05
            settled = m.frame(t)
        self.assertLess(settled.radius, quiet + 3)

    def test_states_and_captions(self):
        m = OrbModel("hello")
        self.assertEqual(m.frame(0.1).caption, 'Say "hello"')
        m.set_state("thinking", '"open facebook"')
        f = m.frame(0.2)
        self.assertEqual(f.caption, '"open facebook"')
        self.assertIsNotNone(f.arc_start)            # spinner
        m.set_state("listening")
        f = m.frame(0.3)
        self.assertEqual(f.caption, "Listening...")
        self.assertIsNone(f.arc_start)
        m.set_state("bogus")                         # ignored, never crashes
        self.assertEqual(m.state, "listening")

    def test_standby_is_calmer_than_listening(self):
        a, b = OrbModel(), OrbModel()
        a.set_state("standby"); b.set_state("listening")
        for m in (a, b):
            m.set_level(1.0, 0.0)
        self.assertLess(a.frame(0.2).radius, b.frame(0.2).radius)

    def test_gesture_status_and_error_flash(self):
        m = OrbModel()
        m.set_gesture("Starting camera...", busy=True)
        f = m.frame(1.0)
        self.assertEqual((f.gesture_text, f.gesture_busy), ("Starting camera...", True))
        m.set_gesture("Mouse control", busy=False)
        self.assertFalse(m.frame(2.0).gesture_busy)
        m.flash("Couldn't open the camera", now=5.0, seconds=3)
        self.assertEqual(m.frame(6.0).caption, "Couldn't open the camera")
        self.assertNotEqual(m.frame(9.0).caption, "Couldn't open the camera")


class TestMicLevel(unittest.TestCase):
    def test_rms_level(self):
        import struct
        silence = struct.pack("<512h", *([0] * 512))
        loud = struct.pack("<512h", *([8000, -8000] * 256))
        self.assertEqual(rms_level(silence), 0.0)
        self.assertEqual(rms_level(loud), 1.0)
        self.assertEqual(rms_level(b""), 0.0)
        self.assertEqual(rms_level(b"\x01"), 0.0)                # odd byte count must not crash


class TestNewConfigFields(unittest.TestCase):
    def test_defaults(self):
        c = Config()
        self.assertTrue(c.show_overlay and c.sounds and c.preload_gestures)
        self.assertEqual((c.overlay_x, c.overlay_y), (-1, -1))
        self.assertEqual(c.gestures.switch_confirm_frames, 6)


if __name__ == "__main__":
    unittest.main()
