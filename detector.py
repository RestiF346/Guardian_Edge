"""
Guardian Edge - F1 streaming detector.

Design constraint: this file is written to be PORTED TO C on the Cortex-M55.
  - no numpy, no dynamic allocation, no list growth
  - fixed-size ring buffers only
  - plain float math, simple loops

Every function here maps 1:1 onto a C function. Keep it that way.
"""

import math

# ----------------------------------------------------------------------
# Physics
# ----------------------------------------------------------------------
def absolute_humidity(t_c, rh_pct):
    """g/m^3 from temperature (degC) and relative humidity (%). Magnus formula.

    This is THE key feature: combustion releases water vapour so AH rises,
    while solar/HVAC heating leaves AH flat. RH falls in both cases and
    therefore cannot separate them.
    """
    es = 6.112 * math.exp((17.67 * t_c) / (t_c + 243.5))   # hPa
    e = es * rh_pct / 100.0
    return 216.7 * e / (t_c + 273.15)


# ----------------------------------------------------------------------
# Fixed-size ring buffer with least-squares slope
# ----------------------------------------------------------------------
class Ring:
    __slots__ = ("buf", "n", "i", "count", "_xm", "_den")

    def __init__(self, n, dt_s):
        self.buf = [0.0] * n
        self.n = n
        self.i = 0
        self.count = 0
        # precompute the x-deviations once (constant in C)
        xs = [k * dt_s / 60.0 for k in range(n)]          # minutes
        mean = sum(xs) / n
        self._xm = [x - mean for x in xs]
        self._den = sum(v * v for v in self._xm)

    def push(self, v):
        self.buf[self.i] = v
        self.i = (self.i + 1) % self.n
        if self.count < self.n:
            self.count += 1

    def full(self):
        return self.count >= self.n

    def mean(self):
        if self.count == 0:
            return 0.0
        s = 0.0
        for k in range(self.count):
            s += self.buf[k]
        return s / self.count

    def slope_per_min(self):
        """Least-squares slope in units/minute over the whole window."""
        if not self.full():
            return 0.0
        # walk oldest -> newest
        ys = 0.0
        for k in range(self.n):
            ys += self.buf[(self.i + k) % self.n]
        ymean = ys / self.n
        num = 0.0
        for k in range(self.n):
            y = self.buf[(self.i + k) % self.n]
            num += self._xm[k] * (y - ymean)
        return num / self._den


# ----------------------------------------------------------------------
# F1 detector
# ----------------------------------------------------------------------
class F1Detector:
    """2-of-3 vote over a sliding window, with N-window confirmation.

    Features
      f1  dT/dt              degC / min
      f2  d(AH)/dt           g/m^3 / min
      f3  |P - baseline(P)|  hPa
    """

    def __init__(self, cfg):
        self.dt = cfg["sample_period_s"]
        n = int(round(cfg["window_s"] / self.dt))
        self.rt = Ring(n, self.dt)
        self.ra = Ring(n, self.dt)
        self.rp = Ring(n, self.dt)

        self.th_dt = cfg["th_dT_per_min"]
        self.th_dah = cfg["th_dAH_per_min"]
        self.th_dp = cfg["th_dP_hpa"]
        self.confirm = cfg["confirm_windows"]
        self.cooldown_s = cfg.get("cooldown_s", 120)

        self.run = 0
        self.latched = False
        self.cool = 0.0
        self.last = None            # last feature dict, for logging/UI

    def reset(self):
        self.run = 0
        self.latched = False
        self.cool = 0.0

    def update(self, t_c, rh_pct, p_hpa):
        """Feed one sample. Returns None, or an event dict when it alarms."""
        ah = absolute_humidity(t_c, rh_pct)

        # baseline pressure is the window mean BEFORE pushing the new sample
        p_base = self.rp.mean() if self.rp.full() else p_hpa

        self.rt.push(t_c)
        self.ra.push(ah)
        self.rp.push(p_hpa)

        f1 = self.rt.slope_per_min()
        f2 = self.ra.slope_per_min()
        f3 = abs(p_hpa - p_base)

        v1 = 1 if f1 > self.th_dt else 0
        v2 = 1 if f2 > self.th_dah else 0
        v3 = 1 if f3 > self.th_dp else 0
        votes = v1 + v2 + v3

        self.last = {"temp_c": round(t_c, 3), "rh_pct": round(rh_pct, 2),
                     "ah_gm3": round(ah, 4), "press_hpa": round(p_hpa, 3),
                     "dT_per_min": round(f1, 4), "dAH_per_min": round(f2, 4),
                     "dP_hpa": round(f3, 4), "votes": votes,
                     "warm": self.rt.full()}

        if self.cool > 0:
            self.cool -= self.dt
            return None
        if not self.rt.full():
            return None

        if votes >= 2:
            self.run += 1
        else:
            self.run = 0
            self.latched = False

        if self.run >= self.confirm and not self.latched:
            self.latched = True
            self.cool = self.cooldown_s
            sev = "high" if votes == 3 else "medium"
            return {"type": "fire_precursor", "severity": sev,
                    "votes": votes, "features": dict(self.last)}
        return None


# ----------------------------------------------------------------------
# F4 tamper detector (IMU) - cheap, high value, runs alongside F1
# ----------------------------------------------------------------------
class F4Tamper:
    """Detects lift / tilt / impact from accelerometer magnitude and tilt."""

    def __init__(self, cfg):
        self.dt = cfg["sample_period_s"]
        self.tilt_deg = cfg.get("tilt_alarm_deg", 25.0)
        self.impact_g = cfg.get("impact_g", 2.2)
        self.free_g = cfg.get("freefall_g", 0.55)
        self.hold = cfg.get("tamper_hold_s", 1.0)
        self.t_bad = 0.0
        self.latched = False

    def update(self, ax, ay, az):
        mag = math.sqrt(ax * ax + ay * ay + az * az)
        tilt = math.degrees(math.acos(max(-1.0, min(1.0, az / mag)))) if mag > 1e-6 else 0.0

        bad = None
        if mag > self.impact_g:
            bad = "impact"
        elif mag < self.free_g:
            bad = "lifted"
        elif tilt > self.tilt_deg:
            bad = "tilted"

        if bad:
            self.t_bad += self.dt
        else:
            self.t_bad = 0.0
            self.latched = False

        if self.t_bad >= self.hold and not self.latched:
            self.latched = True
            return {"type": "tamper", "severity": "high", "cause": bad,
                    "features": {"accel_g": round(mag, 3),
                                 "tilt_deg": round(tilt, 1)}}
        return None
