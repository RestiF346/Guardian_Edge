"""
Guardian Edge - patrol camera.

Opens a live view when the patrol starts, watches for movement, and grabs
evidence when something happens.

  - live preview window with status overlay
  - motion detection by frame differencing
  - on motion  -> callback (Telegram warning + photo)
  - on tamper  -> capture() called by the detector

Vision runs on the host controller. The on-board OV7675 is wired to the
PSoC Edge but reaching it needs a C driver on a bus this BSP does not
expose, so the pipeline runs here. Trigger -> capture -> alert is identical.

Everything is guarded: no camera just logs and the patrol continues.
"""

import os
import time
import threading


class PatrolCamera:
    def __init__(self, cfg, on_motion=None):
        cfg = cfg or {}
        self.enabled      = bool(cfg.get("enabled", False))
        self.index        = int(cfg.get("device_index", 0))
        self.outdir       = cfg.get("save_dir", "evidence")
        self.show_window  = bool(cfg.get("show_window", True))
        self.motion_on    = bool(cfg.get("motion_detection", True))
        self.min_area     = int(cfg.get("motion_min_area", 4000))
        self.cooldown_s   = float(cfg.get("motion_cooldown_s", 20))
        self.warmup       = int(cfg.get("warmup_frames", 20))
        self.on_motion    = on_motion

        self._frame       = None
        self._lock        = threading.Lock()
        self._stop        = threading.Event()
        self._thread      = None
        self._last_motion = 0.0
        self.status       = "PATROL"       # PATROL / ALARM / TAMPER
        self.info         = ""

        if not self.enabled:
            print("[camera] disabled - set camera.enabled true in config.json")
            return
        try:
            import cv2  # noqa
            os.makedirs(self.outdir, exist_ok=True)
        except ImportError:
            print("[camera] opencv missing - run:  py -m pip install opencv-python")
            self.enabled = False

    # ---------------- lifecycle ----------------
    def start(self):
        if not self.enabled:
            return
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        time.sleep(1.5)                     # let the first frames arrive
        print("[camera] patrol view open")

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def pump(self):
        """Draw the live window. MUST be called from the main thread -
        OpenCV's GUI blocks if imshow runs on a worker thread on Windows."""
        if not self.enabled or not self.show_window:
            return
        with self._lock:
            frame = None if self._frame is None else self._frame
        if frame is None:
            return
        try:
            import cv2
            cv2.imshow("Guardian Edge - patrol view", frame)
            cv2.waitKey(1)
        except Exception as e:
            print(f"[camera] window disabled: {e}")
            self.show_window = False

    def set_status(self, status, info=""):
        self.status = status
        self.info = info

    # ---------------- capture ----------------
    def capture(self, tag="event"):
        """Save the most recent frame. Returns the path, or '' on failure."""
        if not self.enabled:
            return ""
        with self._lock:
            frame = None if self._frame is None else self._frame.copy()
        if frame is None:
            print("[camera] no frame to save")
            return ""
        try:
            import cv2
            path = os.path.join(
                self.outdir, f"{tag}_{time.strftime('%Y%m%d_%H%M%S')}.jpg")
            cv2.imwrite(path, frame)
            print(f"[camera] saved {path}")
            return path
        except Exception as e:
            print(f"[camera] save failed: {e}")
            return ""

    # ---------------- worker ----------------
    def _loop(self):
        import cv2
        import numpy as np

        cap = cv2.VideoCapture(self.index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap = cv2.VideoCapture(self.index)
        if not cap.isOpened():
            print(f"[camera] could not open device {self.index}")
            self.enabled = False
            return

        prev = None
        n = 0

        while not self._stop.is_set():
            ok, frame = cap.read()
            if not ok:
                time.sleep(0.1)
                continue
            n += 1

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            gray = cv2.GaussianBlur(gray, (21, 21), 0)

            moved_area = 0
            boxes = []
            if self.motion_on and prev is not None and n > self.warmup:
                delta = cv2.absdiff(prev, gray)
                th = cv2.threshold(delta, 25, 255, cv2.THRESH_BINARY)[1]
                th = cv2.dilate(th, None, iterations=2)
                cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL,
                                           cv2.CHAIN_APPROX_SIMPLE)
                for c in cnts:
                    a = cv2.contourArea(c)
                    if a < self.min_area:
                        continue
                    moved_area += a
                    boxes.append(cv2.boundingRect(c))
            prev = gray

            # ---- overlay ----
            colour = {"PATROL": (0, 255, 0),
                      "ALARM":  (0, 0, 255),
                      "TAMPER": (0, 165, 255)}.get(self.status, (255, 255, 255))
            for (x, y, w, h) in boxes:
                cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 200, 255), 2)
            cv2.rectangle(frame, (0, 0), (frame.shape[1], 40), (0, 0, 0), -1)
            cv2.putText(frame, f"GUARDIAN EDGE  [{self.status}]",
                        (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, colour, 2)
            cv2.putText(frame, time.strftime("%Y-%m-%d %H:%M:%S"),
                        (10, frame.shape[0] - 15),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            if self.info:
                cv2.putText(frame, self.info, (10, frame.shape[0] - 45),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, colour, 2)
            if boxes:
                cv2.putText(frame, "MOTION", (frame.shape[1] - 150, 28),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 165, 255), 2)

            with self._lock:
                self._frame = frame

            # ---- motion event ----
            if boxes and (time.time() - self._last_motion) > self.cooldown_s:
                self._last_motion = time.time()
                print(f"[camera] MOTION detected (area {int(moved_area)})")
                if self.on_motion:
                    path = self.capture("motion")
                    try:
                        self.on_motion(path, int(moved_area))
                    except Exception as e:
                        print(f"[camera] motion callback failed: {e}")


        cap.release()
        try:
            import cv2
            cv2.destroyAllWindows()
        except Exception:
            pass
