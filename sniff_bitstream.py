#!/usr/bin/env python3
"""
Guardian Edge - Bitstream bus sniffer.

Bitstream Studio / the Simulator publish sensor data on a LOCAL bus:
    WebSocket bus      ws://127.0.0.1:9998
    local MQTT broker  ws://127.0.0.1:8883

You do not know the exact field names yet. This tool connects, dumps the
first messages raw, and tells you which keys to map. Run it with the
Simulator running in VS Code.

    python sniff_bitstream.py                  # try both, dump 20 messages
    python sniff_bitstream.py --url ws://127.0.0.1:9998
    python sniff_bitstream.py --seconds 30

Install first:
    pip install websocket-client
"""

import argparse, json, sys, time, threading

CANDIDATES = ["ws://127.0.0.1:9998", "ws://127.0.0.1:8883"]


def flatten(d, prefix=""):
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            out.update(flatten(v, f"{prefix}{k}."))
    elif isinstance(d, list):
        for i, v in enumerate(d):
            out.update(flatten(v, f"{prefix}{i}."))
    else:
        out[prefix.rstrip(".")] = d
    return out


def numeric_keys(samples):
    """Which flattened keys look like live sensor numbers?"""
    keys = {}
    for s in samples:
        for k, v in flatten(s).items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                keys.setdefault(k, []).append(v)
    return {k: v for k, v in keys.items() if len(v) >= 2}


# match on the LEAF key only, and never on these
IGNORE_LEAF = {"ts","t_ms","time","timestamp","seq","id","uptime","millis",
               "count","index","epoch","tick","frame","len","size"}

GUESS = {
    "temp_c":    ("tempc","temperature","temp","tp"),
    "rh_pct":    ("humidity","humid","hum","rh"),
    "press_hpa": ("pressure","press","baro"),
    "ax": ("ax","accelx","accel_x","x"),
    "ay": ("ay","accely","accel_y","y"),
    "az": ("az","accelz","accel_z","z"),
}


def looks_like_time(vals):
    """Epoch ms/s values masquerading as sensor data."""
    return all(abs(v) > 1e8 for v in vals)


def suggest(keys):
    print("\n--- suggested mapping ---")
    # drop timestamps and counters before matching
    clean = {}
    for k, v in keys.items():
        leaf = k.split(".")[-1].lower()
        if leaf in IGNORE_LEAF or looks_like_time(v):
            continue
        clean[k] = v
    if not clean:
        print("  no sensor-looking fields found - only timestamps/counters.")
        print("  the Simulator is connected but not streaming sensor values.")
        print("  -> press the green PLAY button in Bitstream Studio")
        print("  -> in SENSOR CONFIG, check each sensor is Enabled, then Apply")
        return {}
    hit = {}
    for canon, frags in GUESS.items():
        best = None
        for k in clean:
            leaf = k.split(".")[-1].lower().replace("_", "")
            for rank, f in enumerate(frags):
                if leaf == f or leaf.endswith(f):
                    if best is None or rank < best[0]:
                        best = (rank, k)
        if best:
            hit[canon] = best[1]
    if not hit:
        print("  no automatic match. Candidates, most likely first:\n")
        def rank(item):
            k, v = item
            rng = max(v) - min(v)
            leaf = k.split(".")[-1].lower()
            score = 0
            if 0.001 < rng < 50: score -= 2          # sensor-like variation
            if any(c.isalpha() for c in leaf): score -= 1
            return (score, -rng)
        for k, v in sorted(clean.items(), key=rank)[:25]:
            rng = max(v) - min(v)
            print(f'    {k:44s} last={v[-1]:12.4f}  range={rng:.4f}')
        print("\n  Paste this list to get the mapping written for you.")
    for c, k in hit.items():
        vals = keys[k]
        print(f'  "{c}": "{k}"   (values seen: {vals[0]:.3f} .. {vals[-1]:.3f})')
    missing = [c for c in GUESS if c not in hit]
    if missing:
        print(f"  not matched: {', '.join(missing)}  - pick by hand from the list above")
    print("\nput that dict into BitstreamSource(keymap={...})")
    return hit


def demux(msgs):
    """The TESA stream is multiplexed: one sensor per frame, tagged by
    payload.sensorId, readings in payload.values[]. Group by sensorId so
    each sensor's channels can be identified separately."""
    groups = {}
    for m in msgs:
        f = flatten(m)
        sid = f.get("payload.sensorId")
        if sid is None:
            continue
        g = groups.setdefault(int(sid), {})
        for k, v in f.items():
            if k.startswith("payload.values.") and isinstance(v, (int, float)):
                g.setdefault(k.split(".")[-1], []).append(float(v))
    return groups


def report_demux(msgs):
    groups = demux(msgs)
    if not groups:
        return False
    print("\n=== DEMULTIPLEXED BY sensorId ===")
    print("Cross-check these against the TELEMETRY DATA panel in Bitstream")
    print("Studio - match a number there to a channel here.\n")
    for sid in sorted(groups):
        ch = groups[sid]
        n = len(next(iter(ch.values()))) if ch else 0
        print(f"  sensorId {sid}   ({n} frames)")
        for idx in sorted(ch, key=lambda x: int(x)):
            v = ch[idx]
            lo, hi = min(v), max(v)
            hint = ""
            for scale, unit in ((1.0,""),(0.01,"/100"),(0.001,"/1000")):
                a, b = lo*scale, hi*scale
                if 15 <= b <= 45 and 15 <= a <= 45:   hint = f"  <- temp C{unit}"
                elif 20 <= b <= 95 and 20 <= a <= 95 and not hint: hint = f"  <- humidity %{unit}"
                elif 950 <= b <= 1070 and not hint:   hint = f"  <- pressure hPa{unit}"
                elif 0.7 <= b <= 1.3 and not hint:    hint = f"  <- accel z, g{unit}"
                if hint: break
            print(f"    values.{idx}   last={v[-1]:12.2f}   range {lo:.1f} .. {hi:.1f}{hint}")
        print()
    print("keymap format for config.json:")
    print('  "temp_c":    {"sensorId": ?, "index": ?, "scale": 1.0}')
    print('  "rh_pct":    {"sensorId": ?, "index": ?, "scale": 1.0}')
    print('  "press_hpa": {"sensorId": ?, "index": ?, "scale": 1.0}')
    print("  (use scale 0.01 if the value is 100x too big, etc.)")
    return True


def listen(url, seconds, limit):
    try:
        import websocket
    except ImportError:
        print("pip install websocket-client")
        sys.exit(1)

    msgs, done = [], threading.Event()

    def on_message(ws, message):
        try:
            d = json.loads(message)
        except Exception:
            d = {"_raw": message[:300]}
        msgs.append(d)
        if len(msgs) <= 3:
            print(f"\n[msg {len(msgs)}] {json.dumps(d, ensure_ascii=False)[:600]}")
        elif len(msgs) == 4:
            print("\n... collecting more quietly ...")
        if len(msgs) >= limit:
            done.set(); ws.close()

    def on_error(ws, e):
        print(f"  error: {e}")

    def on_open(ws):
        print(f"  connected to {url}")
        # some buses only stream after a subscribe/hello
        for probe in ('{"type":"subscribe","topic":"#"}', '{"cmd":"hello"}', "HELLO"):
            try: ws.send(probe)
            except Exception: pass

    ws = websocket.WebSocketApp(url, on_message=on_message,
                                on_error=on_error, on_open=on_open)
    t = threading.Thread(target=ws.run_forever, daemon=True)
    t.start()
    done.wait(timeout=seconds)
    try: ws.close()
    except Exception: pass
    return msgs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url")
    ap.add_argument("--seconds", type=float, default=15.0)
    ap.add_argument("--limit", type=int, default=20)
    a = ap.parse_args()

    urls = [a.url] if a.url else CANDIDATES
    for u in urls:
        print(f"\ntrying {u} ...")
        msgs = listen(u, a.seconds, a.limit)
        if not msgs:
            print("  no messages.")
            print("   - is Bitstream Studio open and the Simulator running?")
            print("   - check the port in the extension settings")
            continue

        print(f"\ngot {len(msgs)} message(s) from {u}")
        if report_demux(msgs):
            return
        keys = numeric_keys(msgs)
        print(f"\n--- numeric keys that CHANGE (live sensors) ---")
        for k, v in sorted(keys.items()):
            rng = max(v) - min(v)
            mark = "  <- changing" if rng > 1e-6 else ""
            print(f"  {k:38s} {v[-1]:12.4f}   range {rng:.4f}{mark}")
        suggest(keys)
        return
    print("\nNo bus found. Fall back to:  python run_patrol.py --source sim")


if __name__ == "__main__":
    main()
