"""Floating status orb: small, always-on-top, draggable.

Tk runs in its own thread and everything is created inside it. Other threads only call the
set_* methods (plain attribute writes), so no widget is ever touched from the wrong thread.

  click          -> wake EVIE (no wake phrase needed)
  drag           -> move it (position is remembered)
  right-click    -> Wake / Quit menu
"""
from __future__ import annotations

import threading
import time

from .orb import OrbModel

W, H = 176, 200
BG = "#111827"


class NullUI:
    """Does nothing - used for text mode, or when the overlay is switched off / unavailable."""
    def set_state(self, state, caption=None): pass
    def set_level(self, level): pass
    def set_gesture(self, text, busy=False): pass
    def flash(self, text, seconds=3.5): pass
    def stop(self): pass


class Overlay(NullUI):
    def __init__(self, wake_phrase="hey evie", pos=None, on_quit=None, on_click=None, on_move=None):
        self.model = OrbModel(wake_phrase)
        self._pos = pos
        self._on_quit, self._on_click, self._on_move = on_quit, on_click, on_move
        self._stop = False
        self._ready = threading.Event()
        self.ok = False

    def start(self) -> bool:
        threading.Thread(target=self._run, name="evie-ui", daemon=True).start()
        self._ready.wait(4.0)
        return self.ok

    # ---- thread-safe setters ----
    def set_state(self, state, caption=None): self.model.set_state(state, caption)
    def set_level(self, level): self.model.set_level(level, time.monotonic())
    def set_gesture(self, text, busy=False): self.model.set_gesture(text, busy)
    def flash(self, text, seconds=3.5): self.model.flash(text, time.monotonic(), seconds)
    def stop(self): self._stop = True

    # ---- Tk thread ----
    def _run(self):
        try:
            import tkinter as tk
            root = tk.Tk()
            root.title("EVIE")
            root.overrideredirect(True)
            root.attributes("-topmost", True)
            root.attributes("-alpha", 0.96)
            root.configure(bg=BG)
            sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            x, y = self._pos if self._pos else (sw - W - 28, sh - H - 84)
            root.geometry(f"{W}x{H}+{max(0, min(x, sw - 40))}+{max(0, min(y, sh - 40))}")
            canvas = tk.Canvas(root, width=W, height=H, bg=BG, highlightthickness=0)
            canvas.pack()
            self._wire(tk, root, canvas)
            self.ok = True
        except Exception as e:                                   # no display / no Tk: carry on without it
            print(f"[ui] status orb unavailable: {e}")
            self._ready.set()
            return
        self._ready.set()

        def tick():
            if self._stop:
                root.destroy()
                return
            self._draw(canvas, self.model.frame(time.monotonic()))
            root.after(33, tick)

        tick()
        root.mainloop()

    def _wire(self, tk, root, canvas):
        drag = {"dx": 0, "dy": 0, "x0": 0, "y0": 0, "moved": False}

        def press(e):
            drag.update(dx=e.x_root - root.winfo_x(), dy=e.y_root - root.winfo_y(),
                        x0=e.x_root, y0=e.y_root, moved=False)

        def motion(e):
            if abs(e.x_root - drag["x0"]) + abs(e.y_root - drag["y0"]) > 5:
                drag["moved"] = True
            if drag["moved"]:
                root.geometry(f"+{e.x_root - drag['dx']}+{e.y_root - drag['dy']}")

        def release(e):
            if drag["moved"]:
                if self._on_move:
                    self._on_move(root.winfo_x(), root.winfo_y())
            elif self._on_click:
                self._on_click()

        menu = tk.Menu(root, tearoff=0)
        if self._on_click:
            menu.add_command(label="Wake EVIE", command=self._on_click)
        if self._on_quit:
            menu.add_command(label="Quit EVIE", command=self._on_quit)
        canvas.bind("<ButtonPress-1>", press)
        canvas.bind("<B1-Motion>", motion)
        canvas.bind("<ButtonRelease-1>", release)
        canvas.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))

    @staticmethod
    def _draw(c, f):
        cx, cy = W / 2, 84
        c.delete("all")
        for r, col in reversed(f.rings):
            c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=col, outline="")
        c.create_oval(cx - f.radius, cy - f.radius, cx + f.radius, cy + f.radius, fill=f.core, outline="")
        if f.arc_start is not None:                              # spinner while thinking / starting
            a = f.radius + 6
            c.create_arc(cx - a, cy - a, cx + a, cy + a, start=f.arc_start, extent=90,
                         style="arc", outline="#f9fafb", width=3)
        c.create_text(cx, 160, text=f.caption[:30], fill=f.caption_color, font=("Segoe UI", 10, "bold"))
        if f.gesture_text:
            c.create_text(cx + 8, 182, text=f.gesture_text[:26], fill="#9ca3af", font=("Segoe UI", 9))
            tw = min(len(f.gesture_text), 26) * 3.3 + 14           # badge left of the text
            bx = cx + 8 - tw
            if f.gesture_busy:
                c.create_arc(bx - 5, 177, bx + 5, 187, start=f.gesture_angle, extent=250,
                             style="arc", outline="#f59e0b", width=2)
            else:
                c.create_oval(bx - 4, 178, bx + 4, 186, fill="#22c55e", outline="")
