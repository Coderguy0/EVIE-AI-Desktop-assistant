import io
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evie import config as config_mod
from evie.commands import CommandRouter
from evie.config import Config
from evie.gestures.classify import Gesture, classify, is_thumbs_up
from evie.gestures.geometry import remap
from evie.gestures.window_control import WindowSwitcher
from evie.setup import apply as apply_mod
from evie.setup import hardware, providers, voice_models


class TestGestureAdditions(unittest.TestCase):
    def test_thumbs_up_vs_relaxed_fist(self):
        lm = [(100, 200)] * 21
        lm = list(lm)
        lm[0], lm[9] = (100, 300), (100, 200)               # palm size 100
        lm[5], lm[2], lm[3] = (120, 190), (70, 230), (60, 200)
        lm[4] = (55, 120)                                   # tip well above everything
        self.assertTrue(is_thumbs_up(lm))
        self.assertIs(classify([1, 0, 0, 0, 0], lm), Gesture.THUMB_UP)
        lm[4] = (55, 185)                                   # thumb resting at knuckle height
        self.assertFalse(is_thumbs_up(lm))
        self.assertIs(classify([1, 0, 0, 0, 0], lm), Gesture.NONE)
        self.assertIs(classify([1, 0, 0, 0, 0]), Gesture.NONE)   # no landmarks -> never fires

    def test_remap_reaches_edges(self):
        self.assertEqual(remap(100, 100, 540, 0, 1919, 0.05), 0)
        self.assertEqual(remap(540, 100, 540, 0, 1919, 0.05), 1919)
        self.assertEqual(remap(105, 100, 540, 0, 1919, 0.05), 0)       # inside the overshoot band
        self.assertEqual(remap(0, 100, 540, 0, 1919, 0.05), 0)         # hand outside the box: clamped
        self.assertAlmostEqual(remap(320, 100, 540, 0, 1000, 0.05), 500)
        # without overshoot the edge is only reached at the very edge
        self.assertGreater(remap(105, 100, 540, 0, 1919, 0.0), 0)


class TestWindowSwitcher(unittest.TestCase):
    def test_holds_alt_cycles_then_releases(self):
        pg = mock.MagicMock()
        with mock.patch.dict(sys.modules, {"pyautogui": pg}), mock.patch("evie.gestures.window_control.time.sleep"):
            w = WindowSwitcher(hold=1.5, cooldown=0.45)
            self.assertTrue(w.step("next", now=10.0))
            self.assertFalse(w.step("next", now=10.2))                  # cooldown swallows it
            self.assertTrue(w.step("prev", now=10.6))
            pg.keyDown.assert_called_once_with("alt")                   # held once, not per step
            pg.press.assert_called_once_with("tab")
            pg.hotkey.assert_called_once_with("shift", "tab")
            w.tick(now=11.0)
            pg.keyUp.assert_not_called()                                # still within the hold window
            w.tick(now=12.2)
            pg.keyUp.assert_called_once_with("alt")
            w.release()
            self.assertEqual(pg.keyUp.call_count, 1)                    # release is idempotent


class TestMediaCommands(unittest.TestCase):
    def setUp(self):
        self.r = CommandRouter(Config(), mock.MagicMock())
        p = mock.patch("evie.commands._press")
        self.press = p.start()
        self.addCleanup(p.stop)
        p2 = mock.patch("evie.commands.webbrowser.open")
        self.open = p2.start()
        self.addCleanup(p2.stop)

    def test_media(self):
        self.r.handle("pause the music")
        self.press.assert_called_with("playpause")
        self.r.handle("next song")
        self.press.assert_called_with("nexttrack")
        self.r.handle("previous song")
        self.press.assert_called_with("prevtrack")
        self.r.handle("louder")
        self.press.assert_called_with("volumeup", 5)
        self.r.handle("quieter")
        self.press.assert_called_with("volumedown", 5)
        self.open.assert_not_called()

    def test_play_with_a_name_still_searches(self):
        self.r.handle("play next to me")                      # a song title, not "next"
        self.press.assert_not_called()
        self.assertIn("search_query=next+to+me", self.open.call_args[0][0])


class TestHardware(unittest.TestCase):
    def rec(self, **kw):
        return next(o for o in hardware.recommend(hardware.Hardware(**kw)) if o.recommended).tag

    def test_recommendations(self):
        self.assertEqual(self.rec(ram_gb=4), "llama3.2:1b")
        self.assertEqual(self.rec(ram_gb=16), "llama3.2:3b")                         # CPU only: stay quick
        self.assertEqual(self.rec(ram_gb=32, gpu_name="RTX 3060", vram_gb=12), "qwen2.5:14b")
        self.assertEqual(self.rec(ram_gb=16, gpu_name="GTX 1650", vram_gb=4), "llama3.2:3b")
        self.assertEqual(self.rec(ram_gb=16, unified_memory=True), "llama3.1:8b")
        self.assertEqual(self.rec(), "llama3.2:3b")                                  # nothing detected
        self.assertEqual(sum(o.recommended for o in hardware.recommend(hardware.Hardware(ram_gb=8))), 1)


class TestProviders(unittest.TestCase):
    def test_parsers_filter_to_chat_models(self):
        g = {"models": [
            {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-2.5-pro", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
            {"name": "models/gemini-2.5-flash-preview-tts", "supportedGenerationMethods": ["generateContent"]},
        ]}
        self.assertEqual(providers.parse_gemini(g), ["gemini-2.5-flash", "gemini-2.5-pro"])
        o = {"data": [{"id": "gpt-4o-mini"}, {"id": "gpt-4o-realtime-preview"}, {"id": "text-embedding-3-small"},
                      {"id": "whisper-1"}, {"id": "o3-mini"}, {"id": "gpt-4o"}]}
        self.assertEqual(providers.parse_openai(o), ["gpt-4o", "gpt-4o-mini", "o3-mini"])
        a = {"data": [{"id": "claude-sonnet-5-5"}, {"id": "claude-haiku-5-5"}]}
        self.assertEqual(providers.parse_anthropic(a), ["claude-haiku-5-5", "claude-sonnet-5-5"])

    def test_default_model(self):
        self.assertEqual(providers.default_model("gemini", ["gemini-2.5-flash-lite", "gemini-2.5-flash", "gemini-2.5-pro"]),
                         "gemini-2.5-flash")
        self.assertEqual(providers.default_model("anthropic", ["claude-haiku-5-5", "claude-opus-5-5"]), "claude-haiku-5-5")
        self.assertEqual(providers.default_model("openai", ["gpt-4o", "gpt-4o-mini"]), "gpt-4o-mini")
        self.assertEqual(providers.default_model("openai", ["zzz"]), "zzz")

    def test_bad_key_is_a_friendly_error(self):
        resp = mock.Mock(status_code=401, ok=False)
        with mock.patch("evie.setup.providers.requests.get", return_value=resp):
            with self.assertRaises(providers.ProviderError) as cm:
                providers.list_models("openai", "sk-bad")
        self.assertIn("rejected", str(cm.exception))

    def test_ollama_has(self):
        with mock.patch("evie.setup.providers.ollama_models", return_value=["llama3.2:latest", "qwen2.5:7b"]):
            self.assertTrue(providers.ollama_has("h", "llama3.2"))
            self.assertTrue(providers.ollama_has("h", "qwen2.5:7b"))
            self.assertFalse(providers.ollama_has("h", "llama3.2:3b"))


class TestVoiceModels(unittest.TestCase):
    def test_zip_slip_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            evil = Path(d) / "evil.zip"
            with zipfile.ZipFile(evil, "w") as z:
                z.writestr("../escaped.txt", "x")
            with self.assertRaises(RuntimeError):
                voice_models.safe_extract(evil, Path(d) / "out")
            self.assertFalse((Path(d) / "escaped.txt").exists())

    def test_normal_zip_extracts(self):
        with tempfile.TemporaryDirectory() as d:
            good = Path(d) / "good.zip"
            with zipfile.ZipFile(good, "w") as z:
                z.writestr("model/am/final.mdl", "x")
            (Path(d) / "out").mkdir()
            voice_models.safe_extract(good, Path(d) / "out")
            self.assertTrue((Path(d) / "out" / "model" / "am" / "final.mdl").exists())


class TestApply(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = Path(self.tmp.name)
        for name, val in (("DATA_DIR", p), ("CONFIG_PATH", p / "config.json")):
            patcher = mock.patch.object(config_mod, name, val)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_cloud_provider_saves_key_to_keychain_not_config(self):
        cfg = Config()
        ch = apply_mod.SetupChoices(wake_phrase=" Hey Evie ", address_as="boss", provider="openai",
                                    model="gpt-4o-mini", api_key="sk-secret")
        seen = []
        with mock.patch.object(apply_mod, "set_api_key") as store:
            apply_mod.apply_settings(cfg, ch, lambda m, f: seen.append((m, f)))
        store.assert_called_once_with("openai", "sk-secret")
        saved = config_mod.CONFIG_PATH.read_text()
        self.assertNotIn("sk-secret", saved)                       # never in the config file
        self.assertEqual((cfg.wake_phrases, cfg.address_as, cfg.ai_provider, cfg.ai_model, cfg.setup_complete),
                         (["hey evie"], "boss", "openai", "gpt-4o-mini", True))
        self.assertEqual(seen[-1], ("All set", 1.0))

    def test_keychain_failure_is_readable_and_nothing_is_marked_complete(self):
        cfg = Config()
        ch = apply_mod.SetupChoices(wake_phrase="hey evie", provider="gemini", model="m", api_key="k")
        with mock.patch.object(apply_mod, "set_api_key", side_effect=RuntimeError("no backend")):
            with self.assertRaises(apply_mod.SetupError) as cm:
                apply_mod.apply_settings(cfg, ch)
        self.assertIn("GEMINI_API_KEY", str(cm.exception))
        self.assertFalse(cfg.setup_complete)

    def test_ollama_and_vosk_path(self):
        cfg = Config()
        ch = apply_mod.SetupChoices(wake_phrase="hey evie", stt_engine="vosk", provider="ollama", model="llama3.2:3b")
        pulled = []
        with mock.patch.object(apply_mod, "ensure_vosk_model", return_value=Path("/models/vosk")), \
             mock.patch.object(apply_mod.providers, "ollama_has", return_value=False), \
             mock.patch.object(apply_mod.providers, "ollama_pull",
                               side_effect=lambda h, t, cb: (pulled.append(t), cb("pulling", 0.5))):
            apply_mod.apply_settings(cfg, ch)
        self.assertEqual(pulled, ["llama3.2:3b"])
        self.assertEqual((cfg.stt_engine, cfg.ai_provider, cfg.vosk_model_path),
                         ("vosk", "ollama", str(Path("/models/vosk"))))

    def test_ollama_not_running(self):
        cfg = Config()
        ch = apply_mod.SetupChoices(wake_phrase="hey evie", provider="ollama", model="llama3.2:3b")
        with mock.patch.object(apply_mod.providers, "ollama_has",
                               side_effect=providers.ProviderError("Ollama isn't running")):
            with self.assertRaises(apply_mod.SetupError):
                apply_mod.apply_settings(cfg, ch)

    def test_no_ai(self):
        cfg = Config()
        apply_mod.apply_settings(cfg, apply_mod.SetupChoices(wake_phrase="hey evie"))
        self.assertEqual((cfg.ai_provider, cfg.ai_model, cfg.setup_complete), ("none", "", True))


class _Var:
    def __init__(self, value=""): self._v = value
    def get(self): return self._v
    def set(self, v): self._v = v


class _FakeTk:
    """Stand-in for tk.Tk so the wizard's logic can be exercised without a display."""
    def __init__(self, *a, **k): pass
    def __getattr__(self, name): return mock.MagicMock()


class TestWizardLogic(unittest.TestCase):
    """Builds every page against stub widgets: catches typos/NameErrors in the UI code."""

    def make(self):
        tk_mod = types.ModuleType("tkinter")
        tk_mod.Tk, tk_mod.StringVar, tk_mod.TclError = _FakeTk, _Var, type("TclError", (Exception,), {})
        ttk_mod = mock.MagicMock()
        tk_mod.ttk, tk_mod.messagebox = ttk_mod, mock.MagicMock()
        sys.modules.pop("evie.setup.wizard", None)
        patcher = mock.patch.dict(sys.modules, {"tkinter": tk_mod, "tkinter.ttk": ttk_mod,
                                                "tkinter.messagebox": tk_mod.messagebox})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(sys.modules.pop, "evie.setup.wizard", None)
        from evie.setup import wizard
        with mock.patch.object(wizard.Wizard, "_bg"):
            w = wizard.Wizard(Config())
        return wizard, w

    def test_every_page_builds_and_validation(self):
        wizard, w = self.make()
        for i in range(len(w.pages)):
            w._show(i)
        w.v_wake.set("hi")
        self.assertIn("4 characters", w._validate(1))
        w.v_wake.set("hey evie")
        self.assertIsNone(w._validate(1))
        w.v_provider.set("openai")
        self.assertIn("Connect", w._validate(2))                 # key not verified yet
        w._show(2)
        w._on_models("openai", ["gpt-4o", "gpt-4o-mini"])
        self.assertEqual(w.v_model.get(), "gpt-4o-mini")
        self.assertIsNone(w._validate(2))
        w.v_provider.set("none")
        self.assertIsNone(w._validate(2))

    def test_choices_parse_model_tag_for_ollama(self):
        wizard, w = self.make()
        w.v_provider.set("ollama")
        w.v_model.set("llama3.2:3b  (2 GB) - small, quick  [recommended]")
        self.assertEqual(w._choices().model, "llama3.2:3b")
        w.v_provider.set("gemini"); w.v_model.set("gemini-2.5-flash"); w.v_key.set(" k ")
        c = w._choices()
        self.assertEqual((c.model, c.api_key), ("gemini-2.5-flash", "k"))
        w.v_provider.set("ollama")
        self.assertEqual(w._choices().api_key, "")               # keys only travel with cloud providers

    def test_ollama_page_renders_with_hardware(self):
        wizard, w = self.make()
        w.hw = hardware.Hardware(ram_gb=16, gpu_name="RTX 3060", vram_gb=12)
        w.v_provider.set("ollama")
        w._show(2)
        self.assertIn("qwen2.5:14b", w.v_model.get())


if __name__ == "__main__":
    unittest.main()
