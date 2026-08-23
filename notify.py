"""
Guardian Edge - Telegram alerts.

Every alert carries the robot's location so a responder knows where to go.

Designed so a failure here can never stop the patrol: sending happens on a
background thread with a short timeout, and any error is logged and ignored.
"""

import json
import threading
import urllib.request
import urllib.parse
import urllib.error


class TelegramNotifier:
    def __init__(self, cfg, location=None):
        cfg = cfg or {}
        loc = location or {}
        self.token = cfg.get("bot_token", "")
        self.chat_id = str(cfg.get("chat_id", ""))
        self.zone = loc.get("zone", "")
        self.site = loc.get("site", "")
        self.robot_id = loc.get("robot_id", "GE-01")

        self.enabled = bool(
            cfg.get("enabled", True)
            and self.token and self.chat_id
            and not self.token.startswith("<")
            and not self.chat_id.startswith("<")
            and not self.chat_id.startswith("@")      # username is not a chat id
        )
        if not self.enabled:
            print("[telegram] disabled - need bot_token and a NUMERIC chat_id")

    # ---------------- internals ----------------
    def _where(self):
        bits = [b for b in (self.zone, self.site) if b]
        line = ", ".join(bits) if bits else "location not set"
        return f"\U0001F4CD {line}\n\U0001F916 {self.robot_id}"

    def _post(self, text):
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        data = urllib.parse.urlencode({
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
        }).encode()
        try:
            with urllib.request.urlopen(
                    urllib.request.Request(url, data=data), timeout=8) as r:
                body = json.loads(r.read().decode())
            if body.get("ok"):
                print("[telegram] sent")
            else:
                print(f"[telegram] rejected: {body.get('description')}")
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = json.loads(e.read().decode()).get("description", "")
            except Exception:
                pass
            print(f"[telegram] HTTP {e.code} {detail}")
            if e.code == 400 and "chat not found" in detail.lower():
                print("           -> press START in the bot chat first")
        except Exception as e:
            print(f"[telegram] failed: {e}")

    def send_photo(self, path, caption):
        """Send an image with a caption. Falls back to text if it fails."""
        if not self.enabled:
            return
        def _go():
            try:
                import mimetypes, uuid
                boundary = uuid.uuid4().hex
                with open(path, "rb") as f:
                    img = f.read()
                parts = []
                def field(name, value):
                    parts.append(f"--{boundary}\r\n".encode())
                    parts.append(
                        f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                        .encode())
                    parts.append(f"{value}\r\n".encode())
                field("chat_id", self.chat_id)
                field("caption", caption)
                field("parse_mode", "HTML")
                parts.append(f"--{boundary}\r\n".encode())
                parts.append(
                    'Content-Disposition: form-data; name="photo"; '
                    f'filename="{path.split(chr(92))[-1].split("/")[-1]}"\r\n'
                    .encode())
                parts.append(b"Content-Type: image/jpeg\r\n\r\n")
                parts.append(img)
                parts.append(f"\r\n--{boundary}--\r\n".encode())
                body = b"".join(parts)

                url = f"https://api.telegram.org/bot{self.token}/sendPhoto"
                req = urllib.request.Request(url, data=body)
                req.add_header("Content-Type",
                               f"multipart/form-data; boundary={boundary}")
                with urllib.request.urlopen(req, timeout=20) as r:
                    ok = json.loads(r.read().decode()).get("ok")
                print("[telegram] photo sent" if ok else "[telegram] photo rejected")
            except Exception as e:
                print(f"[telegram] photo failed: {e}")
                self.send(caption)          # at least deliver the text
        threading.Thread(target=_go, daemon=True).start()

    def send(self, text):
        """Fire and forget - never blocks the detector loop."""
        if not self.enabled:
            return
        threading.Thread(target=self._post, args=(text,), daemon=True).start()

    # ---------------- messages ----------------
    def fire_alarm(self, ev):
        f = ev.get("features", {})
        self.send(
            "\U0001F525 <b>The Fire has Started!</b>\n\n"
            f"{self._where()}\n\n"
            f"Temperature: <b>{f.get('temp_c', 0):.1f} \u00b0C</b>\n"
            f"Humidity: {f.get('rh_pct', 0):.1f} %\n"
            f"Absolute humidity: {f.get('ah_gm3', 0):.2f} g/m\u00b3\n"
            f"Rise rate: {f.get('dT_per_min', 0):+.2f} \u00b0C/min\n"
            f"Confidence: {ev.get('votes', 0)} of 2 signals agree\n"
            f"Time: {ev.get('ts', '')}\n\n"
            "<i>Guardian Edge patrol robot</i>"
        )

    def tamper_alarm(self, ev, photo="", ai=""):
        f = ev.get("features", {})
        cause = {"lifted": "robot was lifted",
                 "tilted": "robot was tilted over",
                 "impact": "robot was struck"}.get(ev.get("cause", ""),
                                                  ev.get("cause", "unknown"))
        msg = (
            "\u26A0\uFE0F <b>Robot Tampered With</b>\n\n"
            f"{self._where()}\n\n"
            f"Cause: <b>{cause}</b>\n"
            f"Acceleration: {f.get('accel_g', 0):.2f} g\n"
            f"Tilt: {f.get('tilt_deg', 0):.0f}\u00b0\n"
            f"Time: {ev.get('ts', '')}\n\n"
            + (f"\n\U0001F441 <b>AI:</b> <i>{ai}</i>\n" if ai else "")
            + "\n<i>Guardian Edge patrol robot</i>"
        )
        if photo:
            self.send_photo(photo, msg)
        else:
            self.send(msg)

    def motion_alarm(self, area, photo="", ai=""):
        msg = (
            "\U0001F464 <b>There is something suspicious</b>\n\n"
            f"{self._where()}\n\n"
            "Movement detected in the patrol area.\n"
            f"Motion size: {area} px\n"
            f"Time: {__import__('time').strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
            + (f"\n\U0001F441 <b>AI:</b> <i>{ai}</i>\n" if ai else "")
            + "\n<i>Guardian Edge patrol robot</i>"
        )
        if photo:
            self.send_photo(photo, msg)
        else:
            self.send(msg)

    def hello(self):
        self.send(
            "\u2705 <b>Guardian Edge online</b>\n\n"
            f"{self._where()}\n\n"
            "Patrol started. Monitoring for fire precursors and tampering."
        )
