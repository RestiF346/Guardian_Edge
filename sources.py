"""
Guardian Edge - sensor sources.

All sources yield the same dict:
    {"t": float_seconds, "temp_c":, "rh_pct":, "press_hpa":,
     "ax":, "ay":, "az":}

Swap the source, keep everything downstream identical.
That is the whole point: develop on SimSource today, run SerialSource
on the real board onsite, with zero changes to the detector or publisher.
"""

import math, time, random, json, csv, re


class SimSource:
    """Synthetic sensors. Scenarios reproduce the bench test exactly.

    scenario:
      "quiet"   - baseline only
      "kettle"  - temp up AND absolute humidity up   -> should ALARM
      "dryer"   - temp up, humidity flat (decoy)     -> should NOT alarm
    """

    def __init__(self, scenario="quiet", dt=1.0, onset_s=120.0,
                 t_base=30.0, rh_base=65.0, p_base=1008.0, seed=7,
                 realtime=False):
        self.s = scenario
        self.dt = dt
        self.onset = onset_s
        self.t0, self.rh0, self.p0 = t_base, rh_base, p_base
        self.rng = random.Random(seed)
        self.realtime = realtime
        self.t = 0.0
        # absolute humidity baseline
        es = 6.112 * math.exp((17.67 * t_base) / (t_base + 243.5))
        self.ah0 = 216.7 * (es * rh_base / 100.0) / (t_base + 273.15)

    def _rh_from_ah(self, t_c, ah):
        es = 6.112 * math.exp((17.67 * t_c) / (t_c + 243.5))
        e = ah * (t_c + 273.15) / 216.7
        return max(0.0, min(100.0, 100.0 * e / es))

    def read(self):
        if self.realtime:
            time.sleep(self.dt)
        self.t += self.dt
        r = max(0.0, (self.t - self.onset) / 60.0)      # minutes since onset
        drift = 0.30 * math.sin(2 * math.pi * self.t / 2400.0)

        temp = self.t0 + drift + self.rng.gauss(0, 0.05)
        ah = self.ah0 + self.rng.gauss(0, 0.02)
        press = self.p0 + drift * 0.4 + self.rng.gauss(0, 0.02)

        if self.s == "kettle":
            temp += 0.95 * r * math.exp(-r / 20.0)
            ah += 0.34 * r * math.exp(-r / 20.0)
            press += 0.28 * min(1.0, r / 3.0)
        elif self.s == "dryer":
            temp += 0.80 * r * math.exp(-r / 20.0)
            # ah deliberately unchanged - this is the decoy

        rh = self._rh_from_ah(temp, ah)
        return {"t": self.t, "temp_c": temp, "rh_pct": rh, "press_hpa": press,
                "ax": self.rng.gauss(0, 0.01), "ay": self.rng.gauss(0, 0.01),
                "az": 1.0 + self.rng.gauss(0, 0.01)}


class SerialSource:
    """Reads the TESAIoT board over USB serial.

    The firmware streams TERNION BitStream frames. Baud differs between
    firmware generations - the TESA manual says 115200, the Bitstream
    Studio repo says 921600. CHECK YOURS before the competition.

    Two parsers are supported:
      - JSON lines:  {"temp":30.1,"hum":65.2,"press":1008.1,...}
      - key=value:   T=30.1;H=65.2;P=1008.1
    Extend _parse() to match whatever your board actually emits.
    """

    KEYMAP = {
        "temp_c":    ("temp_c", "temp", "temperature", "t", "sht40_t"),
        "rh_pct":    ("rh_pct", "hum", "humidity", "rh", "h", "sht40_h"),
        "press_hpa": ("press_hpa", "press", "pressure", "p", "dps368_p"),
        "ax": ("ax", "accel_x"), "ay": ("ay", "accel_y"), "az": ("az", "accel_z"),
    }

    def __init__(self, port, baud=115200, timeout=2.0):
        import serial
        self.ser = serial.Serial(port, baud, timeout=timeout)
        self.t = 0.0
        self.last = {"temp_c": 25.0, "rh_pct": 50.0, "press_hpa": 1010.0,
                     "ax": 0.0, "ay": 0.0, "az": 1.0}

    def _parse(self, line):
        line = line.strip()
        if not line:
            return None
        d = None
        if line.startswith("{"):
            try:
                d = json.loads(line)
            except Exception:
                return None
        else:
            pairs = re.findall(r"([A-Za-z_]+)\s*[=:]\s*(-?\d+\.?\d*)", line)
            if not pairs:
                return None
            d = {k.lower(): float(v) for k, v in pairs}

        d = {str(k).lower(): v for k, v in d.items()}
        out = {}
        for canon, aliases in self.KEYMAP.items():
            for a in aliases:
                if a in d:
                    try:
                        out[canon] = float(d[a])
                    except (TypeError, ValueError):
                        pass
                    break
        return out or None

    def read(self):
        raw = self.ser.readline().decode("utf-8", "ignore")
        got = self._parse(raw)
        if got:
            self.last.update(got)
        self.t += 1.0
        return dict(self.last, t=self.t)


class ReplaySource:
    """Replays a CSV recorded by run_patrol.py --record.

    Use this to re-tune thresholds against real captured data without
    needing the board plugged in.
    """

    def __init__(self, path, realtime=False, dt=1.0):
        self.rows = list(csv.DictReader(open(path)))
        self.i = 0
        self.realtime = realtime
        self.dt = dt

    def read(self):
        if self.i >= len(self.rows):
            raise StopIteration
        r = self.rows[self.i]
        self.i += 1
        if self.realtime:
            time.sleep(self.dt)
        return {k: float(r[k]) for k in
                ("t", "temp_c", "rh_pct", "press_hpa", "ax", "ay", "az")
                if k in r}


class BitstreamSource:
    """Reads Bitstream Studio / the Simulator over its local WebSocket bus.

    This is the source to use for the four prep days: no board required,
    but a real streaming pipeline. Onsite you swap it for SerialSource and
    nothing downstream changes.

        pip install websocket-client

        src = BitstreamSource(
            url="ws://127.0.0.1:9998",
            keymap={"temp_c": "sensors.sht40.tempC",
                    "rh_pct": "sensors.sht40.humidity",
                    "press_hpa": "sensors.dps368.pressure"})

    Run sniff_bitstream.py first - it prints the exact keymap to paste here.
    """

    DEFAULT_URL = "ws://127.0.0.1:9998"

    def __init__(self, url=None, keymap=None, dt=1.0, timeout=10.0):
        import websocket, threading
        self.url = url or self.DEFAULT_URL
        self.keymap = keymap or {}
        self.dt = dt
        self.t = 0.0
        self._lock = threading.Lock()
        self._latest = None
        self._connected = threading.Event()
        self.last = {"temp_c": 25.0, "rh_pct": 50.0, "press_hpa": 1010.0,
                     "ax": 0.0, "ay": 0.0, "az": 1.0}

        def on_open(ws):
            self._connected.set()
            for probe in ('{"type":"subscribe","topic":"#"}', '{"cmd":"hello"}'):
                try: ws.send(probe)
                except Exception: pass

        def on_message(ws, message):
            try:
                d = json.loads(message)
            except Exception:
                return
            # multiplexed stream: merge each sensor frame into the cache as it
            # arrives, rather than replacing the whole message
            with self._lock:
                self._latest = d
                for canon, spec in self.keymap.items():
                    if isinstance(spec, dict):
                        v = self._extract_mux(d, spec)
                        if v is not None:
                            self.last[canon] = v

        self._ws = websocket.WebSocketApp(self.url, on_open=on_open,
                                          on_message=on_message)
        threading.Thread(target=self._ws.run_forever, daemon=True).start()
        if not self._connected.wait(timeout):
            raise ConnectionError(
                f"no Bitstream bus at {self.url}\n"
                "  - open Bitstream Studio in VS Code and start the Simulator\n"
                "  - or run: python sniff_bitstream.py")

    @staticmethod
    def _extract_mux(d, spec):
        """TESA multiplexed frame: {"payload":{"sensorId":N,"values":[...]}}
        spec = {"sensorId": N, "index": i, "scale": f}"""
        pl = d.get("payload") if isinstance(d, dict) else None
        if not isinstance(pl, dict):
            return None
        if pl.get("sensorId") != spec.get("sensorId"):
            return None
        vals = pl.get("values")
        if not isinstance(vals, list):
            return None
        i = spec.get("index", 0)
        if i >= len(vals):
            return None
        v = vals[i]
        if not isinstance(v, (int, float)):
            return None
        return float(v) * float(spec.get("scale", 1.0))

    @staticmethod
    def _dig(d, dotted):
        cur = d
        for part in dotted.split("."):
            if isinstance(cur, list):
                try: cur = cur[int(part)]
                except (ValueError, IndexError): return None
            elif isinstance(cur, dict):
                if part not in cur: return None
                cur = cur[part]
            else:
                return None
        return cur if isinstance(cur, (int, float)) else None

    def read_nowait(self):
        """Return the latest cached sample immediately, no sleep.
        Lets the caller pace the loop and keep the camera window smooth."""
        self.t += self.dt
        with self._lock:
            d = self._latest
        if d:
            for canon, spec in self.keymap.items():
                if isinstance(spec, dict):
                    v = self._extract_mux(d, spec)
                elif isinstance(spec, str) and not spec.startswith("<"):
                    v = self._dig(d, spec)
                else:
                    v = None
                if v is not None:
                    self.last[canon] = float(v)
        return dict(self.last, t=self.t)

    def read(self):
        time.sleep(self.dt)
        self.t += self.dt
        with self._lock:
            d = self._latest
        if d:
            for canon, spec in self.keymap.items():
                if isinstance(spec, dict):          # multiplexed form
                    v = self._extract_mux(d, spec)
                elif isinstance(spec, str) and not spec.startswith("<"):
                    v = self._dig(d, spec)
                else:
                    v = None
                if v is not None:
                    self.last[canon] = float(v)
        return dict(self.last, t=self.t)

    def close(self):
        try: self._ws.close()
        except Exception: pass
