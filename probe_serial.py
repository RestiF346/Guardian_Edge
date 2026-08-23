#!/usr/bin/env python3
"""
Guardian Edge - serial probe.

Run this the moment you plug in the board. It lists ports, tries every
plausible baud, and tells you which one produces sane data.

    python probe_serial.py                 # list ports
    python probe_serial.py --port COM5     # auto-detect baud on that port
    python probe_serial.py --port COM5 --baud 921600 --dump

Wrong baud looks like garbage bytes, and chasing that on day one costs
hours. Twenty seconds here removes the whole question.
"""

import argparse, sys, time

CANDIDATES = [921600, 115200, 460800, 230400, 57600, 38400, 9600]


def list_ports():
    from serial.tools import list_ports
    ports = list(list_ports.comports())
    if not ports:
        print("No serial ports found.")
        print("  - is the board plugged in?")
        print("  - Windows: install the KitProg3 driver (TESAIoT Flasher -> Install Driver)")
        print("  - Linux: you may need   sudo usermod -aG dialout $USER   then log out/in")
        return []
    print(f"{len(ports)} port(s):\n")
    for p in ports:
        tag = ""
        blob = f"{p.description} {p.manufacturer or ''}".lower()
        if "kitprog" in blob or "infineon" in blob or "cypress" in blob:
            tag = "   <-- looks like the DevKit"
        print(f"  {p.device:22s} {p.description}{tag}")
    return [p.device for p in ports]


def score(chunk):
    """How plausible is this as real telemetry rather than baud garbage?"""
    if not chunk:
        return 0.0, "no data"
    printable = sum(1 for b in chunk if 32 <= b < 127 or b in (9, 10, 13))
    ratio = printable / len(chunk)
    text = chunk.decode("utf-8", "ignore")
    bonus = 0.0
    for token in ("{", "temp", "hum", "press", "sht", "dps", "bmi",
                  "HELLO", "=", ":", ","):
        if token.lower() in text.lower():
            bonus += 0.05
    lines = text.count("\n")
    if lines >= 2:
        bonus += 0.15
    return min(1.0, ratio + bonus), text[:160].replace("\r", "")


def probe(port, bauds, seconds=2.0, dump=False):
    import serial
    results = []
    print(f"\nprobing {port} ...\n")
    for b in bauds:
        try:
            with serial.Serial(port, b, timeout=0.4) as s:
                s.reset_input_buffer()
                buf = bytearray()
                t_end = time.time() + seconds
                while time.time() < t_end:
                    buf.extend(s.read(512))
        except Exception as e:
            print(f"  {b:>7} baud   ERROR  {e}")
            continue

        sc, preview = score(bytes(buf))
        flag = "OK  " if sc > 0.85 else ("hmm " if sc > 0.55 else "junk")
        print(f"  {b:>7} baud   {flag} score={sc:.2f}  {len(buf):5d} bytes")
        if dump and buf:
            print(f"           | {preview}")
        results.append((sc, b, len(buf), preview))

    results.sort(reverse=True)
    print()
    if not results or results[0][0] < 0.5:
        print("No baud produced clean data.")
        print("  - has the firmware been flashed? (hex/ folder in the repo)")
        print("  - unplug and replug USB, then retry")
        print("  - some firmware only streams AFTER the host sends a HELLO;")
        print("    open Bitstream Studio once, then run this again")
        return None

    best = results[0]
    print(f"BEST: {best[1]} baud  (score {best[0]:.2f})")
    print(f"sample: {best[3][:120]}")
    print(f"\nset this in config.json:   \"serial\": {{ \"baud\": {best[1]} }}")
    print(f"then run:  python run_patrol.py --source serial "
          f"--port {port} --baud {best[1]} --minutes 2 --record probe.csv")
    return best[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--baud", type=int, help="test only this baud")
    ap.add_argument("--seconds", type=float, default=2.0)
    ap.add_argument("--dump", action="store_true", help="show raw preview")
    a = ap.parse_args()

    try:
        import serial  # noqa
    except ImportError:
        print("pip install pyserial")
        sys.exit(1)

    ports = list_ports()
    if not a.port:
        print("\nrerun with:  python probe_serial.py --port <PORT>")
        return
    probe(a.port, [a.baud] if a.baud else CANDIDATES, a.seconds, a.dump)


if __name__ == "__main__":
    main()
