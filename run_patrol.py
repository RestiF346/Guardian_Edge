#!/usr/bin/env python3
"""
Guardian Edge - patrol runner.

Examples
  python run_patrol.py --source sim --scenario kettle
  python run_patrol.py --source sim --scenario dryer
  python run_patrol.py --source serial --port COM5 --baud 115200 --record run1.csv
  python run_patrol.py --source replay --file run1.csv
  python run_patrol.py --verify              # check the audit chain
"""

import argparse, json, os, sys, time, csv, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from guardian.detector import F1Detector, F4Tamper
from guardian.sources import SimSource, SerialSource, ReplaySource, BitstreamSource
from guardian.eventlog import EventLog, EventQueue
from guardian.publisher import Publisher, NullPublisher
from guardian.notify import TelegramNotifier
from guardian.robot import RobotBase
from guardian.camera import PatrolCamera
from guardian.vision import VisionAI

HERE = os.path.dirname(os.path.abspath(__file__))
CAL_T = 0.0
CAL_RH = 0.0
CFG = os.path.join(HERE, "config.json")


def load_cfg():
    with open(CFG, encoding="utf-8") as f:
        return json.load(f)


def iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _beep(kind="fire"):
    """Audible alarm from the host. The board flashes its own LED
    independently, so the alert works even with no laptop attached."""
    try:
        import winsound
        if kind == "fire":
            for _ in range(3):
                winsound.Beep(2500, 400)
                winsound.Beep(1800, 400)
        else:
            winsound.Beep(1200, 250)
            winsound.Beep(1600, 250)
    except Exception:
        print("\a", end="", flush=True)     # terminal bell fallback


def _wait_and_read(src, cam, dt):
    """Wait one sample period, keeping the camera window redrawing smoothly.
    Without this the window only updates once per second and looks frozen."""
    if hasattr(src, "read_nowait"):
        t_end = time.time() + dt
        while time.time() < t_end:
            cam.pump()
            time.sleep(0.03)          # ~30 fps
        return src.read_nowait()
    cam.pump()
    return src.read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="sim",
                    choices=["sim", "serial", "replay", "bitstream"])
    ap.add_argument("--scenario", default="kettle",
                    choices=["quiet", "kettle", "dryer"])
    ap.add_argument("--port", default="/dev/ttyUSB0")
    ap.add_argument("--baud", type=int, default=None)
    ap.add_argument("--file", default="run1.csv")
    ap.add_argument("--record", default=None, help="write raw samples to CSV")
    ap.add_argument("--minutes", type=float, default=15.0)
    ap.add_argument("--realtime", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    cfg = load_cfg()
    _cal = cfg.get("calibration", {})
    global CAL_T, CAL_RH
    CAL_T  = float(_cal.get("temp_offset_c", 0.0))
    CAL_RH = float(_cal.get("rh_offset_pct", 0.0))
    if CAL_T or CAL_RH:
        print(f"[cal] offset applied: {CAL_T:+.1f} C, {CAL_RH:+.1f} %RH")
    log = EventLog(os.path.join(HERE, cfg["paths"]["event_log"]))
    q = EventQueue(os.path.join(HERE, cfg["paths"]["queue"]))

    if a.verify:
        ok, msg = log.verify()
        print(("PASS  " if ok else "FAIL  ") + msg)
        sys.exit(0 if ok else 1)

    # ---------------- source ----------------
    dt = cfg["detector"]["sample_period_s"]
    if a.source == "sim":
        src = SimSource(a.scenario, dt=dt, onset_s=cfg["sim"]["onset_s"],
                        realtime=a.realtime)
        label = f"sim/{a.scenario}"
    elif a.source == "serial":
        baud = a.baud or cfg["serial"]["baud"]
        src = SerialSource(a.port, baud)
        label = f"serial {a.port}@{baud}"
    elif a.source == "bitstream":
        bs = cfg.get("bitstream", {})
        src = BitstreamSource(url=bs.get("url"), keymap=bs.get("keymap", {}), dt=dt)
        label = f"bitstream {bs.get('url') or BitstreamSource.DEFAULT_URL}"
    else:
        src = ReplaySource(a.file, realtime=a.realtime, dt=dt)
        label = f"replay {a.file}"

    # ---------------- publisher ----------------
    m = cfg["mqtt"]
    use_real = m.get("device_id") and not m["device_id"].startswith("<")
    if use_real:
        pub = Publisher(m, on_command=lambda t, p: print(f"[cmd] {t} {p}"))
    else:
        pub = NullPublisher()
    pub.start()

    tg = TelegramNotifier(cfg.get("telegram", {}), cfg.get("location", {}))
    tg.hello()

    vis = VisionAI(cfg.get("vision", {}))

    def _on_motion(path, area):
        tg.motion_alarm(area, path, vis.describe(path))

    cam = PatrolCamera(cfg.get("camera", {}), on_motion=_on_motion)
    cam.start()
    bot = RobotBase(cfg.get("robot", {}))
    bot.go()                       # start patrolling

    f1 = F1Detector(cfg["detector"])
    f4 = F4Tamper(cfg["detector"])

    rec = None
    if a.record:
        rec = csv.writer(open(os.path.join(HERE, a.record), "w", newline=""))
        rec.writerow(["t", "temp_c", "rh_pct", "press_hpa", "ax", "ay", "az"])

    n = int(a.minutes * 60 / dt)
    print(f"Guardian Edge - patrol start | source={label} | "
          f"{a.minutes:g} min | window={cfg['detector']['window_s']}s")
    print("-" * 68)

    alarms = 0
    first_t = None
    try:
        for _ in range(n):
            try:
                s = _wait_and_read(src, cam, dt)
            except StopIteration:
                break

            if rec:
                rec.writerow([round(s.get(k, 0.0), 4) for k in
                              ("t", "temp_c", "rh_pct", "press_hpa", "ax", "ay", "az")])

            # sensor offset - the board self-heats, so raw readings sit
            # several degrees above true room temperature. This corrects the
            # DISPLAYED value; detection is slope-based so it is unaffected.
            s["temp_c"] = s["temp_c"] + CAL_T
            s["rh_pct"] = max(0.0, min(100.0, s["rh_pct"] + CAL_RH))

            ev = f1.update(s["temp_c"], s["rh_pct"], s["press_hpa"])
            tv = f4.update(s.get("ax", 0.0), s.get("ay", 0.0), s.get("az", 1.0))

            # tamper_dbg: show accel state once a minute so you can verify
            if not a.quiet and int(s["t"]) % 60 == 0:
                import math as _m
                _ax, _ay, _az = s.get("ax",0.0), s.get("ay",0.0), s.get("az",1.0)
                _mag = _m.sqrt(_ax*_ax + _ay*_ay + _az*_az)
                _tilt = _m.degrees(_m.acos(max(-1.0, min(1.0, _az/_mag)))) if _mag > 1e-6 else 0.0
                print(f"           accel {_mag:.2f}g  tilt {_tilt:4.1f}deg")

            for e in (ev, tv):
                if not e:
                    continue
                alarms += 1
                if first_t is None:
                    first_t = s["t"]
                e["ts"] = iso()
                e["device_id"] = m.get("device_id", "unprovisioned")
                rc = log.append(e)
                e["log_hash"] = rc["hash"][:16]

                if e["type"] == "fire_precursor":
                    threading.Thread(target=_beep, args=("fire",),
                                     daemon=True).start()
                    cam.set_status("ALARM", "fire precursor")
                    bot.stop()     # halt at the hazard, do not drive into it
                    tg.fire_alarm(e)
                elif e["type"] == "tamper":
                    threading.Thread(target=_beep, args=("tamper",),
                                     daemon=True).start()
                    cam.set_status("TAMPER", "robot moved")
                    shot = cam.capture("tamper")
                    tg.tamper_alarm(e, shot, vis.describe(shot))

                payload = {"timestamp": e["ts"], "value": e["features"].get("temp_c", 0.0),
                           "event": e}
                if not pub.publish(payload):
                    q.push(payload)
                    where = f"QUEUED (depth {q.depth()})"
                else:
                    where = "SENT"
                print(f"  t={s['t']:6.0f}s  ** {e['type'].upper()} "
                      f"[{e['severity']}] votes={e.get('votes','-')}  {where}")

            # periodic status
            if not a.quiet and int(s["t"]) % 60 == 0 and f1.last and f1.last["warm"]:
                L = f1.last
                print(f"  t={s['t']:6.0f}s  T={L['temp_c']:5.2f}C "
                      f"RH={L['rh_pct']:5.1f}% AH={L['ah_gm3']:5.2f} "
                      f"dT={L['dT_per_min']:+.3f} dAH={L['dAH_per_min']:+.3f} "
                      f"votes={L['votes']}")

            # drain the backlog whenever the link is up
            if getattr(pub, "connected", False) and q.depth():
                sent = q.drain(pub.publish)
                if sent:
                    print(f"  [sync] flushed {sent} queued event(s)")
    finally:
        pub.stop()
        bot.close()
        cam.stop()

    print("-" * 68)
    onset = cfg["sim"]["onset_s"] if a.source == "sim" else None
    if alarms and onset is not None:
        print(f"RESULT: {alarms} alarm(s) | first at t={first_t:.0f}s "
              f"= onset+{first_t - onset:.0f}s")
    else:
        print(f"RESULT: {alarms} alarm(s)")
    print(f"queue depth: {q.depth()}   audit log: {log.path}")


if __name__ == "__main__":
    main()
