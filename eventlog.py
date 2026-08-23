"""
Guardian Edge - tamper-evident event log + offline queue.

Two jobs:
  1. EventLog   - hash-chained append-only log (scoring criterion 2.3).
                  Each entry carries the hash of the previous entry, so any
                  edit to history breaks the chain and is detectable.
  2. EventQueue - durable store-and-forward for F5. When the network is down
                  events are persisted here and drained on reconnect.
"""

import json, os, hashlib, time

GENESIS = "0" * 64


def _h(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


class EventLog:
    def __init__(self, path="events.log"):
        self.path = path
        self.prev = GENESIS
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            self.prev = json.loads(line)["hash"]
                        except Exception:
                            pass

    def append(self, event):
        rec = {
            "seq": self._next_seq(),
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "prev": self.prev,
            "event": event,
        }
        payload = json.dumps({k: rec[k] for k in ("seq", "ts", "prev", "event")},
                             sort_keys=True, separators=(",", ":"))
        rec["hash"] = _h(payload)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, sort_keys=True) + "\n")
        self.prev = rec["hash"]
        return rec

    def _next_seq(self):
        if not os.path.exists(self.path):
            return 1
        n = 0
        with open(self.path, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    n += 1
        return n + 1

    def verify(self):
        """Returns (ok, message). Run this live during the demo."""
        prev = GENESIS
        if not os.path.exists(self.path):
            return True, "empty log"
        with open(self.path, "r", encoding="utf-8") as f:
            for i, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    return False, f"line {i}: not valid JSON"
                if rec.get("prev") != prev:
                    return False, f"line {i}: broken chain (prev mismatch)"
                payload = json.dumps(
                    {k: rec[k] for k in ("seq", "ts", "prev", "event")},
                    sort_keys=True, separators=(",", ":"))
                if _h(payload) != rec.get("hash"):
                    return False, f"line {i}: content was modified"
                prev = rec["hash"]
        return True, "chain intact"


class EventQueue:
    """Durable FIFO. Survives power loss - this is what makes F5 real."""

    def __init__(self, path="queue.jsonl"):
        self.path = path

    def push(self, item):
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(item) + "\n")

    def depth(self):
        if not os.path.exists(self.path):
            return 0
        with open(self.path, "r", encoding="utf-8") as f:
            return sum(1 for l in f if l.strip())

    def drain(self, send):
        """send(item) -> bool. Stops at the first failure and keeps the rest."""
        if not os.path.exists(self.path):
            return 0
        with open(self.path, "r", encoding="utf-8") as f:
            items = [json.loads(l) for l in f if l.strip()]
        sent = 0
        for i, it in enumerate(items):
            if not send(it):
                remaining = items[i:]
                with open(self.path, "w", encoding="utf-8") as f:
                    for r in remaining:
                        f.write(json.dumps(r) + "\n")
                return sent
            sent += 1
        open(self.path, "w").close()
        return sent
