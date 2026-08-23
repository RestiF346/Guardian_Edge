#!/usr/bin/env python3
"""
Guardian Edge - threshold calibration.

The thresholds in config.json came from a physics model, not from an SHT40.
Real sensors have response lag and self-heating, and every room has different
HVAC behaviour. Tuning in your bedroom and demoing in a convention hall is
how teams end up with a robot that alarms all day.

Workflow
  1. Record QUIET baseline in the actual room (30+ min, nothing happening):
       python run_patrol.py --source serial --port COM5 --minutes 30 \
                            --record baseline_venue.csv --quiet

  2. Derive thresholds from that noise floor:
       python calibrate.py --baseline baseline_venue.csv

  3. Record the kettle test and confirm it still fires:
       python run_patrol.py --source serial --port COM5 --minutes 8 \
                            --record kettle_venue.csv --quiet
       python calibrate.py --baseline baseline_venue.csv --event kettle_venue.csv

  4. Write the result:
       python calibrate.py --baseline baseline_venue.csv --apply
"""

import argparse, csv, json, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from guardian.detector import absolute_humidity, Ring


def features(path, dt, window_s):
    """Recompute the three detector features over a recorded CSV."""
    rows = list(csv.DictReader(open(path)))
    n = int(round(window_s / dt))
    rt, ra, rp = Ring(n, dt), Ring(n, dt), Ring(n, dt)
    f1s, f2s, f3s = [], [], []
    for r in rows:
        t = float(r["temp_c"]); h = float(r["rh_pct"]); p = float(r["press_hpa"])
        ah = absolute_humidity(t, h)
        base = rp.mean() if rp.full() else p
        rt.push(t); ra.push(ah); rp.push(p)
        if rt.full():
            f1s.append(rt.slope_per_min())
            f2s.append(ra.slope_per_min())
            f3s.append(abs(p - base))
    return f1s, f2s, f3s, len(rows)


def pct(v, q):
    if not v:
        return 0.0
    s = sorted(v)
    k = min(len(s) - 1, max(0, int(round(q / 100.0 * (len(s) - 1)))))
    return s[k]


def stats(v):
    if not v:
        return 0.0, 0.0
    m = sum(v) / len(v)
    sd = math.sqrt(sum((x - m) ** 2 for x in v) / max(1, len(v) - 1))
    return m, sd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True, help="quiet-room recording")
    ap.add_argument("--event", help="kettle/heat recording, to validate")
    ap.add_argument("--margin", type=float, default=1.30,
                    help="safety multiplier over the noise floor")
    ap.add_argument("--percentile", type=float, default=99.5)
    ap.add_argument("--apply", action="store_true", help="write config.json")
    a = ap.parse_args()

    cfg_path = os.path.join(HERE, "config.json")
    cfg = json.load(open(cfg_path, encoding="utf-8"))
    dt = cfg["detector"]["sample_period_s"]
    win = cfg["detector"]["window_s"]

    f1, f2, f3, nrows = features(a.baseline, dt, win)
    print(f"baseline: {a.baseline}  ({nrows} samples, "
          f"{nrows*dt/60:.1f} min)\n")

    names = ["dT/dt  (degC/min)", "dAH/dt (g/m3/min)", "dP     (hPa)"]
    new = []
    for nm, v in zip(names, (f1, f2, f3)):
        m, sd = stats(v)
        p = pct(v, a.percentile)
        th = max(p, m + 3 * sd) * a.margin
        new.append(th)
        print(f"  {nm:22s} mean={m:+.4f}  sd={sd:.4f}  "
              f"p{a.percentile:g}={p:+.4f}   -> threshold {th:.4f}")

    keys = ["th_dT_per_min", "th_dAH_per_min", "th_dP_hpa"]
    print("\nproposed thresholds")
    for k, old, nv in zip(keys, [cfg["detector"][k] for k in keys], new):
        arrow = "raise" if nv > old else "lower"
        print(f"  {k:18s} {old:.4f}  ->  {nv:.4f}   ({arrow})")

    if a.event:
        e1, e2, e3, en = features(a.event, dt, win)
        hit = sum(1 for x, y, z in zip(e1, e2, e3)
                  if (x > new[0]) + (y > new[1]) + (z > new[2]) >= 2)
        print(f"\nvalidation: {a.event}")
        print(f"  peak dT/dt  = {max(e1):+.4f}   (threshold {new[0]:.4f})")
        print(f"  peak dAH/dt = {max(e2):+.4f}   (threshold {new[1]:.4f})")
        print(f"  windows reaching 2-of-3: {hit} / {len(e1)}")
        if hit >= cfg["detector"]["confirm_windows"]:
            print("  PASS - event still detected with the new thresholds")
        else:
            print("  FAIL - thresholds now too high. Lower --margin and retry.")

    if a.apply:
        for k, nv in zip(keys, new):
            cfg["detector"][k] = round(nv, 4)
        json.dump(cfg, open(cfg_path, "w", encoding="utf-8"),
                  indent=2, ensure_ascii=False)
        print(f"\nwritten to {cfg_path}")
    else:
        print("\n(dry run - add --apply to write config.json)")


if __name__ == "__main__":
    main()
