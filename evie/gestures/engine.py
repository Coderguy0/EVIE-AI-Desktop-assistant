"""Gesture engine: one background thread owns the camera, the preview window and
all gesture controllers. The camera is only open while gestures are enabled."""
from __future__ import annotations

import sys
import threading
import time
import traceback

from .classify import Gesture, GestureDebouncer, classify, fingers_up


class GestureEngine:
    MODES = ("mouse", "volume")
    LABELS = {"mouse": "Mouse control", "volume": "Volume control"}

    def __init__(self, cfg, ui=None):
        self.cfg = cfg
        self.ui = ui or _NullUI()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._mode = "mouse"

    # ---- public API (called from the voice thread) ---------------------
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def mode(self) -> str:
        return self._mode

    def start(self, mode: str = "mouse") -> bool:
        """Returns True if the camera had to be started (takes a few seconds), False if it
        was already running and only the mode changed."""
        if mode not in self.MODES:
            raise ValueError(f"mode must be one of {self.MODES}")
        self._mode = mode            # if already running this hot-switches the mode
        if self.running:
            return False
        self._stop.clear()
        self.ui.set_gesture("Starting camera...", busy=True)       # instant feedback, before any slow import
        self._thread = threading.Thread(target=self._run, name="evie-gestures", daemon=True)
        self._thread.start()
        return True

    def preload(self) -> None:
        """Import the heavy vision libraries in the background so the first start is quick."""
        def work():
            try:
                import cv2  # noqa: F401
                import mediapipe as mp
                mp.solutions.hands          # noqa: B018  (triggers the lazy import)
                import pyautogui  # noqa: F401
            except Exception:
                pass
        threading.Thread(target=work, name="evie-preload", daemon=True).start()

    def _open_camera(self, cv2):
        idx = self.cfg.camera_index
        if sys.platform == "win32":
            # The default Windows backend (MSMF) can take 10-30 s to open a webcam; DirectShow takes ~1 s.
            cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
            if cap.isOpened():
                return cap
            cap.release()
        return cv2.VideoCapture(idx)

    def _chime(self) -> None:
        if not self.cfg.sounds:
            return
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_OK)
        except Exception:
            pass

    def stop(self) -> None:
        self._stop.set()
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=3)

    def wait(self) -> None:
        try:
            while self.running:
                time.sleep(0.2)
        except KeyboardInterrupt:
            self.stop()

    # ---- gesture thread -------------------------------------------------
    def _run(self) -> None:
        try:
            self._loop()
        except Exception:
            traceback.print_exc()
            print("[gestures] stopped because of an error")
            self.ui.flash("Gesture control hit an error")
        finally:
            self.ui.set_gesture(None)

    def _loop(self) -> None:
        import cv2
        import pyautogui

        from .hand_tracker import HandTracker
        from .mouse_control import MouseControl
        from .tab_control import SwipeTabControl
        from .window_control import WindowSwitcher

        g = self.cfg.gestures
        show = self.cfg.show_preview
        cap = self._open_camera(cv2)
        if not cap.isOpened():
            print("[gestures] couldn't open the camera")
            self.ui.flash("Couldn't open the camera")
            return
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, g.cam_width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, g.cam_height)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)                 # always the freshest frame

        tracker = HandTracker(max_hands=1)
        mouse = tabs = volume = None
        switcher = WindowSwitcher(g.switch_hold, g.switch_cooldown)
        debounce = GestureDebouncer(g.stable_frames)
        prev = Gesture.NONE
        state_frames = 0
        first_frame, shown_mode = True, None
        last_t, fps = time.monotonic(), 0.0
        window = "EVIE gestures  (press q to close)"
        print("[gestures] on. 1 finger=move  2=click  3=scroll up  4=scroll down  "
              "open palm swipe=switch tab  thumbs-up=next window  pinky=previous window")

        try:
            while not self._stop.is_set():
                ok, img = cap.read()
                if not ok:
                    time.sleep(0.02)
                    continue
                if first_frame:                     # camera + model are really up now
                    first_frame = False
                    self._chime()
                if shown_mode != self._mode:
                    shown_mode = self._mode
                    self.ui.set_gesture(self.LABELS[shown_mode], busy=False)
                img = cv2.flip(img, 1)            # mirror view: hand right = cursor right
                h, w = img.shape[:2]
                tracker.process(img, draw=show)
                lm = tracker.landmarks(img)
                status = self._mode.upper()

                if self._mode == "volume":
                    if volume is None:
                        from .volume_control import VolumeControl
                        volume = VolumeControl(g)
                    if lm:
                        level = volume.update(lm)
                        status += f"  {int(level * 100)}%"
                        if show:
                            self._draw_volume(cv2, img, lm, level)
                else:
                    if mouse is None:
                        mouse = MouseControl(w, h, g)
                        tabs = SwipeTabControl(w, g)
                    raw = classify(fingers_up(lm), lm) if lm else Gesture.NONE
                    gesture = debounce.update(raw)
                    changed = gesture != prev
                    state_frames = 0 if changed else state_frames + 1
                    if changed:
                        mouse.reset_move()
                        tabs.reset()
                    prev = gesture
                    status += f"  {gesture.value}"
                    if show:
                        x0, y0, x1, y1 = mouse.active_box()
                        cv2.rectangle(img, (x0, y0), (x1, y1), (255, 0, 255), 2)
                    if lm:
                        self._mouse_mode(cv2, img, lm, gesture, changed, state_frames, mouse, tabs, switcher, show, g)
                    switcher.tick()

                if show:
                    now = time.monotonic()
                    fps = 0.9 * fps + 0.1 * (1.0 / max(now - last_t, 1e-6))
                    last_t = now
                    cv2.putText(img, f"{status}  {int(fps)}fps", (20, 40),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 120, 0), 2)
                    cv2.imshow(window, img)
                    if cv2.waitKey(1) & 0xFF in (ord("q"), 27):
                        break
        except pyautogui.FailSafeException:
            print("[gestures] failsafe (mouse in top-left corner) - gesture control stopped")
        finally:
            switcher.release()                    # never leave Alt stuck down
            cap.release()
            tracker.close()
            if volume is not None:
                volume.close()
            if show:
                cv2.destroyAllWindows()
            self._stop.set()
            print("[gestures] off")

    @staticmethod
    def _mouse_mode(cv2, img, lm, gesture, changed, state_frames, mouse, tabs, switcher, show, g):
        from .tab_control import SwipeTabControl

        if gesture is Gesture.MOVE:
            x, y = lm[8]
            mouse.move(x, y)
            if show:
                cv2.circle(img, (x, y), 12, (255, 0, 255), cv2.FILLED)
        elif gesture is Gesture.CLICK:
            if changed and mouse.click() and show:       # once per gesture, not machine-gun
                cv2.circle(img, lm[12], 18, (0, 255, 0), cv2.FILLED)
        elif gesture is Gesture.SCROLL_UP:
            mouse.scroll(+1)
        elif gesture is Gesture.SCROLL_DOWN:
            mouse.scroll(-1)
        elif gesture in (Gesture.THUMB_UP, Gesture.PINKY):
            if state_frames == g.switch_confirm_frames:    # held long enough; fires once per hold
                direction = "next" if gesture is Gesture.THUMB_UP else "prev"
                if switcher.step(direction):
                    print(f"[gestures] {direction} window")
        elif gesture is Gesture.PALM:
            direction = tabs.update(lm[9][0])
            if direction:
                print(f"[gestures] {direction} tab")
                SwipeTabControl.press(direction)

    @staticmethod
    def _draw_volume(cv2, img, lm, level):
        (x1, y1), (x2, y2) = lm[4], lm[8]
        cv2.line(img, (x1, y1), (x2, y2), (255, 0, 255), 3)
        for p in ((x1, y1), (x2, y2), ((x1 + x2) // 2, (y1 + y2) // 2)):
            cv2.circle(img, p, 12, (255, 0, 255), cv2.FILLED)
        cv2.rectangle(img, (50, 150), (85, 400), (0, 255, 0), 3)
        cv2.rectangle(img, (50, int(400 - level * 250)), (85, 400), (0, 255, 0), cv2.FILLED)


class _NullUI:
    def set_gesture(self, text, busy=False): pass
    def flash(self, text, seconds=3.5): pass
