"""First-run setup window. Tkinter ships with Python, so users install nothing extra.

All slow work (network, hardware probing, downloads) runs in worker threads and talks
to the UI through a queue - Tk widgets are only ever touched from the main thread.
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from ..config import Config
from . import providers
from .apply import SetupChoices, SetupError, apply_settings
from .hardware import detect, recommend
from .voice_models import VOSK_MODELS

CLOUD = {"gemini", "openai", "anthropic"}
PROVIDER_ROWS = [
    ("gemini", "Google Gemini", "https://aistudio.google.com/apikey"),
    ("openai", "OpenAI (ChatGPT / GPT)", "https://platform.openai.com/api-keys"),
    ("anthropic", "Anthropic (Claude)", "https://console.anthropic.com/settings/keys"),
    ("ollama", "Local model with Ollama - fully private, runs on this PC", None),
    ("none", "No AI for now - voice commands and gestures only", None),
]
NICE = {"gemini": "Gemini", "openai": "OpenAI", "anthropic": "Anthropic", "ollama": "Ollama (local)",
        "none": "no AI"}

PRIVACY = (
    "\u2022  EVIE runs on your computer. There is no EVIE account, no EVIE server and no "
    "telemetry - the app never phones home.\n\n"
    "\u2022  Your API key is stored in your operating system's keychain and is only ever sent to "
    "the AI company you choose.\n\n"
    "\u2022  Pick a local model and offline voice and nothing leaves your PC at all.\n\n"
    "\u2022  Conversation logging is off unless you turn it on."
)


class Wizard(tk.Tk):
    PAD = 18

    def __init__(self, cfg: Config):
        super().__init__()
        self.title("EVIE setup")
        self.geometry("620x600")
        self.resizable(False, False)

        self.cfg = cfg
        self.result: Config | None = None
        self._busy = False
        self._q: queue.Queue = queue.Queue()
        self.hw = None
        self.options: list = []
        self._models_ok = False
        self._models: list[str] = []

        self.v_wake = tk.StringVar(value=(cfg.wake_phrases[0] if cfg.wake_phrases else "hey evie"))
        self.v_addr = tk.StringVar(value=cfg.address_as or "sir")
        self.v_stt = tk.StringVar(value="vosk" if cfg.stt_engine == "vosk" else "google")
        self.v_lang = tk.StringVar(value=next(iter(VOSK_MODELS)))
        self.v_provider = tk.StringVar(value=cfg.ai_provider if cfg.ai_provider != "none" else "gemini")
        self.v_key = tk.StringVar()
        self.v_model = tk.StringVar()
        self.v_status = tk.StringVar()
        self.v_test = tk.StringVar()
        self._last_provider = self.v_provider.get()

        self.pages = [self._page_welcome, self._page_voice, self._page_ai, self._page_finish]
        self.idx = 0

        self.body = ttk.Frame(self, padding=self.PAD)
        self.body.pack(fill="both", expand=True)
        foot = ttk.Frame(self, padding=(self.PAD, 0, self.PAD, self.PAD))
        foot.pack(fill="x")
        foot.columnconfigure(1, weight=1)
        self.btn_back = ttk.Button(foot, text="Back", command=self._back)
        self.btn_back.grid(row=0, column=0)
        self.lbl_step = ttk.Label(foot, text="", foreground="#777")
        self.lbl_step.grid(row=0, column=1)
        self.btn_next = ttk.Button(foot, text="Next", command=self._next)
        self.btn_next.grid(row=0, column=2)

        self.protocol("WM_DELETE_WINDOW", self._close)
        self._bg(detect, lambda hw: self._on_hw(hw), lambda e: None)
        self.after(100, self._poll)
        self._show(0)

    # ------------------------------------------------------------------ plumbing
    def _bg(self, fn, ok, err):
        def worker():
            try:
                res = fn()
            except Exception as e:                      # noqa: BLE001 - shown to the user
                self._q.put((err, e))
            else:
                self._q.put((ok, res))
        threading.Thread(target=worker, daemon=True).start()

    def _poll(self):
        try:
            while True:
                cb, arg = self._q.get_nowait()
                try:
                    cb(arg)
                except tk.TclError:                     # widget was destroyed meanwhile
                    pass
        except queue.Empty:
            pass
        try:
            self.after(100, self._poll)
        except tk.TclError:                             # window already destroyed
            pass

    def _show(self, i: int):
        self.idx = i
        for w in self.body.winfo_children():
            w.destroy()
        self.pages[i]()
        last = i == len(self.pages) - 1
        self.btn_next.config(text="Finish" if last else "Next")
        self.btn_back.config(state="disabled" if i == 0 else "normal")
        self.lbl_step.config(text=f"Step {i + 1} of {len(self.pages)}")

    def _title(self, text: str):
        ttk.Label(self.body, text=text, font=("Segoe UI", 16, "bold")).pack(anchor="w", pady=(0, 10))

    def _text(self, text: str, **kw):
        ttk.Label(self.body, text=text, justify="left", wraplength=560, **kw).pack(anchor="w", pady=(0, 8))

    def _back(self):
        if not self._busy and self.idx > 0:
            self._show(self.idx - 1)

    def _close(self):
        if not self._busy:
            self.destroy()

    def _on_hw(self, hw):
        self.hw = hw
        if self.idx == 2 and self.v_provider.get() == "ollama":
            self._render_ai_detail()

    # ------------------------------------------------------------------ pages
    def _page_welcome(self):
        self._title("Welcome to EVIE")
        self._text("Your hands-free desktop assistant. Let's set it up - about two minutes.")
        box = ttk.LabelFrame(self.body, text="Your privacy", padding=14)
        box.pack(fill="x", pady=10)
        ttk.Label(box, text=PRIVACY, justify="left", wraplength=540).pack(anchor="w")

    def _page_voice(self):
        self._title("Voice")
        self._text("What should wake EVIE up? Two or more words work best - single short words get "
                   "triggered by accident.")
        row = ttk.Frame(self.body)
        row.pack(fill="x")
        ttk.Entry(row, textvariable=self.v_wake, width=30).pack(side="left")
        ttk.Button(row, text="Test with my microphone", command=self._test_wake).pack(side="left", padx=8)
        ttk.Label(self.body, textvariable=self.v_test, foreground="#555", wraplength=560).pack(anchor="w", pady=(4, 12))

        self._text("How should EVIE address you?")
        ttk.Entry(self.body, textvariable=self.v_addr, width=20).pack(anchor="w", pady=(0, 14))

        box = ttk.LabelFrame(self.body, text="Speech recognition", padding=12)
        box.pack(fill="x")
        ttk.Radiobutton(
            box, value="google", variable=self.v_stt, command=self._toggle_lang,
            text="Online (Google) - most accurate, nothing to download.\n"
                 "    Your voice is sent to Google to be transcribed.",
        ).pack(anchor="w", pady=2)
        ttk.Radiobutton(
            box, value="vosk", variable=self.v_stt, command=self._toggle_lang,
            text="Offline (Vosk) - private, works without internet.\n"
                 "    Downloads a ~40 MB model once. Slightly less accurate.",
        ).pack(anchor="w", pady=2)
        self.lang_row = ttk.Frame(box)
        ttk.Label(self.lang_row, text="Language / accent:").pack(side="left")
        ttk.Combobox(self.lang_row, textvariable=self.v_lang, values=list(VOSK_MODELS),
                     state="readonly", width=20).pack(side="left", padx=6)
        self._toggle_lang()

    def _toggle_lang(self):
        if self.v_stt.get() == "vosk":
            self.lang_row.pack(anchor="w", padx=22, pady=(4, 0))
        else:
            self.lang_row.pack_forget()

    def _test_wake(self):
        if self.v_stt.get() == "vosk":
            self.v_test.set("The offline engine is tested on first launch (the model isn't downloaded yet).")
            return
        self.v_test.set("Listening for 5 seconds - say your wake phrase now...")

        def work():
            from ..speech import Listener
            return Listener().listen(timeout=5, phrase_limit=4)

        self._bg(work, self._on_test, lambda e: self.v_test.set(f"Microphone problem: {e}"))

    def _on_test(self, text):
        wake = self.v_wake.get().strip().lower()
        if not text:
            self.v_test.set("Didn't catch anything - try again a bit closer to the microphone.")
        elif wake and wake in text:
            self.v_test.set(f'Heard "{text}" - that works.')
        else:
            self.v_test.set(f'Heard "{text}" - that doesn\'t match your phrase. '
                            "Try another phrase if this keeps happening.")

    def _page_ai(self):
        self._title("Choose your AI")
        self._text("EVIE answers questions with an AI model. Pick one - you can change it any time "
                   "by running setup again.")
        for key, label, _ in PROVIDER_ROWS:
            ttk.Radiobutton(self.body, text=label, value=key, variable=self.v_provider,
                            command=self._render_ai_detail).pack(anchor="w", pady=2)
        self.detail = ttk.Frame(self.body)
        self.detail.pack(fill="both", expand=True, pady=(14, 0))
        self._render_ai_detail()

    def _render_ai_detail(self):
        for w in self.detail.winfo_children():
            w.destroy()
        p = self.v_provider.get()
        if p != self._last_provider:                    # different provider -> different key/model
            self.v_key.set("")
            self.v_model.set("")
            self.v_status.set("")
            self._models_ok = False
            self._models = []
            self._last_provider = p
        if p in CLOUD:
            self._detail_cloud(p)
        elif p == "ollama":
            self._detail_ollama()
        else:
            ttk.Label(self.detail, text="EVIE will still open sites, play music, control media and "
                      "respond to gestures. You can add an AI later.", wraplength=560,
                      justify="left").pack(anchor="w")

    def _detail_cloud(self, p: str):
        url = next(u for k, _, u in PROVIDER_ROWS if k == p)
        ttk.Label(self.detail, text="API key").pack(anchor="w")
        ttk.Entry(self.detail, textvariable=self.v_key, show="\u2022", width=56).pack(anchor="w", pady=(2, 6))
        row = ttk.Frame(self.detail)
        row.pack(anchor="w")
        ttk.Button(row, text="Get a key", command=lambda: webbrowser.open(url)).pack(side="left")
        ttk.Button(row, text="Connect", command=lambda: self._connect(p)).pack(side="left", padx=8)
        ttk.Label(self.detail, textvariable=self.v_status, wraplength=560, justify="left",
                  foreground="#555").pack(anchor="w", pady=6)
        ttk.Label(self.detail, text="Model").pack(anchor="w")
        self.cb_model = ttk.Combobox(self.detail, textvariable=self.v_model, state="disabled", width=44)
        self.cb_model.pack(anchor="w", pady=(2, 0))
        if self._models_ok and self._models:
            self.cb_model.config(values=self._models, state="readonly")

    def _connect(self, p: str):
        key = self.v_key.get().strip()
        if not key:
            self.v_status.set("Paste your API key first.")
            return
        self.v_status.set("Checking your key...")
        self._bg(lambda: providers.list_models(p, key), lambda m: self._on_models(p, m),
                 lambda e: self.v_status.set(f"Couldn't connect: {e}"))

    def _on_models(self, p: str, models: list[str]):
        if self.v_provider.get() != p:
            return
        self._models = models
        self.cb_model.config(values=models, state="readonly")
        self.v_model.set(providers.default_model(p, models))
        self._models_ok = True
        self.v_status.set(f"Connected - key accepted. {len(models)} models available.")

    def _detail_ollama(self):
        if self.hw is None:
            ttk.Label(self.detail, text="Checking your hardware...").pack(anchor="w")
            return
        self.options = recommend(self.hw)
        ttk.Label(self.detail, text=f"Your PC: {self.hw.summary()}", wraplength=560).pack(anchor="w")
        ttk.Label(self.detail, text="Model to download", font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(10, 2))
        labels = [o.label() for o in self.options]
        self.cb_model = ttk.Combobox(self.detail, textvariable=self.v_model, values=labels,
                                     state="readonly", width=70)
        self.cb_model.pack(anchor="w")
        if not self.v_model.get():
            rec = next(o for o in self.options if o.recommended)
            self.v_model.set(rec.label())
        ttk.Label(self.detail, textvariable=self.v_status, wraplength=560, justify="left",
                  foreground="#555").pack(anchor="w", pady=8)
        row = ttk.Frame(self.detail)
        row.pack(anchor="w")
        ttk.Button(row, text="Download Ollama", command=lambda: webbrowser.open("https://ollama.com/download")).pack(side="left")
        ttk.Button(row, text="Re-check", command=self._check_ollama).pack(side="left", padx=8)
        self._check_ollama()

    def _check_ollama(self):
        self.v_status.set("Looking for Ollama...")
        host = self.cfg.ollama_host

        def done(running):
            self._models_ok = bool(running)
            self.v_status.set(
                "Ollama is running - the model will be downloaded when you press Finish."
                if running else
                "Ollama wasn't found. Install it from ollama.com, start it, then press Re-check."
            )

        self._bg(lambda: providers.ollama_running(host), done, lambda e: self.v_status.set(str(e)))

    def _page_finish(self):
        self._title("Ready")
        ch = self._choices()
        voice = "offline (Vosk)" if ch.stt_engine == "vosk" else "online (Google)"
        model = f", model {ch.model}" if ch.model else ""
        self._text(
            f'Wake phrase:  "{ch.wake_phrase}"\n'
            f"Voice recognition:  {voice}\n"
            f"AI:  {NICE[ch.provider]}{model}"
        )
        self._text("Press Finish to save your settings"
                   + (" and download what's needed. This may take a few minutes." if self._needs_downloads(ch) else "."))
        self.progress = ttk.Progressbar(self.body, length=560, maximum=1.0)
        self.progress.pack(anchor="w", pady=(12, 4))
        self.lbl_progress = ttk.Label(self.body, text="", wraplength=560, justify="left")
        self.lbl_progress.pack(anchor="w")

    # ------------------------------------------------------------------ navigation / finish
    def _choices(self) -> SetupChoices:
        p = self.v_provider.get()
        model = self.v_model.get().strip()
        if p == "ollama":
            model = model.split()[0] if model else ""       # "llama3.2:3b  (2 GB) - ..." -> tag
        return SetupChoices(
            wake_phrase=self.v_wake.get().strip(),
            address_as=self.v_addr.get().strip() or "sir",
            stt_engine=self.v_stt.get(),
            vosk_lang=self.v_lang.get(),
            provider=p,
            model="" if p == "none" else model,
            api_key=self.v_key.get().strip() if p in CLOUD else "",
        )

    @staticmethod
    def _needs_downloads(ch: SetupChoices) -> bool:
        return ch.stt_engine == "vosk" or ch.provider == "ollama"

    def _validate(self, idx: int) -> str | None:
        if idx == 1:
            if len(self.v_wake.get().strip()) < 4:
                return "Please choose a wake phrase of at least 4 characters, e.g. \"hey evie\"."
        if idx == 2:
            p = self.v_provider.get()
            if p in CLOUD and not (self._models_ok and self.v_model.get().strip()):
                return "Paste your API key and press Connect first - that checks the key and loads the models."
            if p == "ollama" and not (self._models_ok and self.v_model.get().strip()):
                return "Ollama needs to be installed and running first. Press Re-check once it is."
        return None

    def _next(self):
        if self._busy:
            return
        err = self._validate(self.idx)
        if err:
            messagebox.showwarning("EVIE setup", err, parent=self)
            return
        if self.idx == len(self.pages) - 1:
            self._finish()
        else:
            self._show(self.idx + 1)

    def _finish(self):
        ch = self._choices()
        self._busy = True
        self.btn_next.config(state="disabled")
        self.btn_back.config(state="disabled")

        def progress(msg, frac):
            self._q.put((self._on_progress, (msg, frac)))

        self._bg(lambda: apply_settings(self.cfg, ch, progress), self._on_done, self._on_fail)

    def _on_progress(self, arg):
        msg, frac = arg
        self.lbl_progress.config(text=msg + "...")
        self.progress["value"] = frac

    def _on_done(self, cfg: Config):
        self.result = cfg
        self.v_key.set("")                                  # drop the key from memory
        messagebox.showinfo("EVIE", "All set! EVIE is starting.\n\nSay your wake phrase to begin.", parent=self)
        self.destroy()

    def _on_fail(self, e: Exception):
        self._busy = False
        self.btn_next.config(state="normal")
        self.btn_back.config(state="normal")
        self.lbl_progress.config(text="")
        self.progress["value"] = 0
        messagebox.showerror("EVIE setup", str(e) if isinstance(e, SetupError) else f"Something went wrong: {e}",
                             parent=self)


def run_wizard(cfg: Config) -> Config | None:
    """Shows the wizard. Returns the saved Config, or None if the user closed it."""
    wiz = Wizard(cfg)
    wiz.mainloop()
    return wiz.result
