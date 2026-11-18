import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evie import config as config_mod
from evie.ai.base import AIError, AIProvider
from evie.commands import CommandRouter
from evie.config import Config
from evie.gestures.classify import Gesture, GestureDebouncer, classify, fingers_up
from evie.gestures.tab_control import SwipeTabControl


class FakeGestures:
    def __init__(self):
        self.calls = []
    def start(self, mode): self.calls.append(("start", mode))
    def stop(self): self.calls.append(("stop",))


def hand(thumb=0, index=0, middle=0, ring=0, pinky=0):
    """Synthetic upright hand: 21 (x, y) landmarks."""
    lm = [(100, 200)] * 21
    lm = list(lm)
    lm[17] = (160, 150)                       # pinky base
    lm[3] = (60, 150); lm[4] = (20, 140) if thumb else (130, 150)
    for tip, up in zip((8, 12, 16, 20), (index, middle, ring, pinky)):
        lm[tip - 2] = (100, 120)              # PIP
        lm[tip] = (100, 60) if up else (100, 150)
    return lm


class TestGestures(unittest.TestCase):
    def test_fingers(self):
        self.assertEqual(fingers_up(hand(1, 1, 1, 1, 1)), [1, 1, 1, 1, 1])
        self.assertEqual(fingers_up(hand(0, 1, 0, 0, 0)), [0, 1, 0, 0, 0])

    def test_classify_matches_spec(self):
        self.assertIs(classify([0, 1, 0, 0, 0]), Gesture.MOVE)
        self.assertIs(classify([1, 1, 0, 0, 0]), Gesture.MOVE)     # thumb ignored
        self.assertIs(classify([0, 1, 1, 0, 0]), Gesture.CLICK)
        self.assertIs(classify([0, 1, 1, 1, 0]), Gesture.SCROLL_UP)
        self.assertIs(classify([0, 1, 1, 1, 1]), Gesture.SCROLL_DOWN)
        self.assertIs(classify([1, 1, 1, 1, 1]), Gesture.PALM)
        self.assertIs(classify([0, 0, 0, 0, 1]), Gesture.PINKY)    # previous window
        self.assertIs(classify([1, 0, 0, 0, 1]), Gesture.PINKY)    # shaka counts too
        self.assertIs(classify([0, 0, 1, 0, 0]), Gesture.NONE)     # middle finger alone: nothing
        self.assertIs(classify([0, 0, 0, 0, 0]), Gesture.NONE)

    def test_debounce(self):
        d = GestureDebouncer(3)
        self.assertIs(d.update(Gesture.CLICK), Gesture.NONE)
        self.assertIs(d.update(Gesture.CLICK), Gesture.NONE)
        self.assertIs(d.update(Gesture.CLICK), Gesture.CLICK)
        self.assertIs(d.update(Gesture.MOVE), Gesture.CLICK)       # one-frame flicker ignored

    def test_swipe(self):
        cfg = config_mod.GestureConfig()
        s = SwipeTabControl(640, cfg)
        self.assertIsNone(s.update(200, now=0.0))
        self.assertEqual(s.update(400, now=0.2), "next")
        self.assertIsNone(s.update(600, now=0.4))                  # cooldown
        s2 = SwipeTabControl(640, cfg)
        s2.update(400, now=0.0)
        self.assertEqual(s2.update(200, now=0.2), "prev")
        s3 = SwipeTabControl(640, cfg)                             # slow drift: no trigger
        for i in range(10):
            self.assertIsNone(s3.update(200 + i * 5, now=i * 0.3))


class TestRouter(unittest.TestCase):
    def setUp(self):
        self.g = FakeGestures()
        self.r = CommandRouter(Config(), self.g)
        patcher = mock.patch("evie.commands.webbrowser.open")
        self.open = patcher.start()
        self.addCleanup(patcher.stop)
        with mock.patch.dict(os.environ, {}, clear=False):
            pass

    def test_open_sites(self):
        self.assertIn("Opening", self.r.handle("open youtube"))
        self.open.assert_called_with("https://www.youtube.com/")
        self.r.handle("open up linkedin")
        self.open.assert_called_with("https://www.linkedin.com/feed/")
        self.r.handle("youtube")                                   # "open up" wake + bare name
        self.assertEqual(self.open.call_count, 3)

    def test_unknown_name_searches_the_web_instead_of_giving_up(self):
        reply = self.r.handle("open flibbertigibbet")
        self.assertIn("searched the web", reply)
        self.assertIn("q=flibbertigibbet", self.open.call_args[0][0])

    def test_play_and_search(self):
        self.r.handle("play blinding lights")
        self.assertIn("search_query=blinding+lights", self.open.call_args[0][0])
        self.r.handle("search for python tutorials")
        self.assertIn("q=python+tutorials", self.open.call_args[0][0])

    def test_gesture_commands(self):
        self.r.handle("enable mouse")
        self.r.handle("enable volume control")
        self.r.handle("stop gestures")
        self.assertEqual(self.g.calls, [("start", "mouse"), ("start", "volume"), ("stop",)])

    def test_falls_through_to_ai(self):
        self.assertIsNone(self.r.handle("why is the sky blue"))
        self.assertIsNone(self.r.handle("volume of a sphere"))     # mentions volume, but no on/off verb


class FakeAI(AIProvider):
    name = "fake"
    def __init__(self, fail=False):
        super().__init__("sys", max_history=4)
        self.fail = fail
    def _complete(self, messages):
        if self.fail:
            raise RuntimeError("boom")
        return f"echo {messages[-1]['content']}"


class TestAI(unittest.TestCase):
    def test_history_trim_and_roles(self):
        ai = FakeAI()
        for i in range(5):
            ai.ask(f"q{i}")
        self.assertEqual(len(ai.history), 4)
        self.assertEqual(ai.history[0]["role"], "user")

    def test_failure_rolls_back(self):
        ai = FakeAI(fail=True)
        with self.assertRaises(AIError):
            ai.ask("hi")
        self.assertEqual(ai.history, [])


class TestConfig(unittest.TestCase):
    def test_roundtrip_and_partial_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config.json"
            with mock.patch.object(config_mod, "DATA_DIR", Path(d)), mock.patch.object(config_mod, "CONFIG_PATH", p):
                cfg = Config.load()                                # creates defaults
                self.assertTrue(p.exists())
                p.write_text(json.dumps({"ai_provider": "ollama", "gestures": {"scroll_amount": 99}, "junk": 1}))
                cfg = Config.load()
                self.assertEqual(cfg.ai_provider, "ollama")
                self.assertEqual(cfg.gestures.scroll_amount, 99)
                self.assertEqual(cfg.gestures.cam_width, 640)      # missing keys keep defaults


if __name__ == "__main__":
    unittest.main()
