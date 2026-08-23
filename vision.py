"""
Guardian Edge - AI scene description.

When the camera captures evidence, ask a vision model what it shows, and put
that description in the Telegram alert. Turns "motion detected" into
"a person in a dark jacket is reaching toward the device".

Supports Google Gemini (free tier) or Anthropic Claude. Set whichever key
you have in config.json - the provider is picked automatically.

Never blocks the patrol: runs on the caller's thread with a short timeout,
and any failure just returns an empty string so the alert still goes out.
"""

import base64
import json
import urllib.request
import urllib.error


PROMPT = (
    "You are the vision system of a security patrol robot. "
    "In ONE short sentence, describe what is happening in this image. "
    "Focus on people, what they are doing, and anything unusual. "
    "If you see no person, say what the scene contains. "
    "Be factual and brief - this goes into a security alert."
)


class VisionAI:
    def __init__(self, cfg):
        cfg = cfg or {}
        self.gemini_key = cfg.get("gemini_api_key", "")
        self.claude_key = cfg.get("anthropic_api_key", "")
        self.timeout = float(cfg.get("timeout_s", 15))

        def _real(k):
            return bool(k) and not k.startswith("<")

        if _real(self.gemini_key):
            self.provider = "gemini"
        elif _real(self.claude_key):
            self.provider = "claude"
        else:
            self.provider = None

        self.enabled = bool(cfg.get("enabled", False)) and self.provider is not None
        if cfg.get("enabled") and not self.enabled:
            print("[vision] no API key set - add gemini_api_key to config.json")
        elif self.enabled:
            print(f"[vision] ready ({self.provider})")

    # ---------------- providers ----------------
    def _gemini(self, b64):
        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               f"gemini-2.0-flash:generateContent?key={self.gemini_key}")
        body = {
            "contents": [{
                "parts": [
                    {"text": PROMPT},
                    {"inline_data": {"mime_type": "image/jpeg", "data": b64}},
                ]
            }]
        }
        req = urllib.request.Request(
            url, data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            d = json.loads(r.read().decode())
        return d["candidates"][0]["content"]["parts"][0]["text"].strip()

    def _claude(self, b64):
        url = "https://api.anthropic.com/v1/messages"
        body = {
            "model": "claude-sonnet-4-6",
            "max_tokens": 150,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "image",
                     "source": {"type": "base64",
                                "media_type": "image/jpeg",
                                "data": b64}},
                    {"type": "text", "text": PROMPT},
                ]
            }]
        }
        req = urllib.request.Request(
            url, data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json",
                     "x-api-key": self.claude_key,
                     "anthropic-version": "2023-06-01"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            d = json.loads(r.read().decode())
        return "".join(p.get("text", "") for p in d.get("content", [])).strip()

    # ---------------- api ----------------
    def describe(self, image_path):
        """Return a one-line description, or '' if unavailable."""
        if not self.enabled or not image_path:
            return ""
        try:
            with open(image_path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode()
        except Exception as e:
            print(f"[vision] could not read {image_path}: {e}")
            return ""

        try:
            text = self._gemini(b64) if self.provider == "gemini" else self._claude(b64)
            text = " ".join(text.split())          # collapse newlines
            print(f"[vision] {text}")
            return text
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode()[:200]
            except Exception:
                pass
            print(f"[vision] HTTP {e.code} {detail}")
            return ""
        except Exception as e:
            print(f"[vision] failed: {e}")
            return ""
